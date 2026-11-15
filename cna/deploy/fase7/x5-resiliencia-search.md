# X5: preparación de S1

La tabla 8 exige latencia artificial de 2 s hacia la API BookStack mediante
tc netem, timeout, reintentos con backoff exponencial, interruptor de circuito
y ausencia de saturación de hilos. No se acredita el ensayo con pruebas unitarias.

Revisión inicial: Reader tenía timeout de socket, pero no circuito ni
reintentos HTTP. Se implementan para las lecturas REST reales de S1:

| Variable | Valor por defecto | Alcance |
| --- | --- | --- |
| BOOKSTACK_TIMEOUT | 4 | Timeout de operaciones de socket en segundos; no es un plazo total del job. |
| BOOKSTACK_MAX_ATTEMPTS | 3 | Máximo de intentos por lectura; solo fallos temporales. |
| BOOKSTACK_BACKOFF_SECONDS | 0.5 | Esperas exponenciales: 0,5 y 1 s con tres intentos. |
| BOOKSTACK_MAX_CONCURRENT | 2 | Lecturas admitidas simultáneamente, incluidos reintentos y sus esperas; exceso rechazado sin cola. |
| BOOKSTACK_CIRCUIT_FAILURES | 2 | Lecturas agotadas que abren el circuito. |
| BOOKSTACK_CIRCUIT_RESET_SECONDS | 10 | Espera antes de admitir una única prueba semiabierta. |

El circuito es compartido dentro del proceso S1. HTTP 403/404 en detalle
mantiene el comportamiento de contenido no visible. Otros errores permanentes
no se reintentan; nunca se deshabilita TLS. La prueba semiabierta usa un solo
intento y cierra al responder correctamente; al fallar vuelve a abrir.
Los logs conservan request_id y agregan intento, espera y tipo de fallo,
sin token, cabeceras ni cuerpo de BookStack. Prometheus expone llamadas
admitidas, límite y estado del circuito (0 cerrado, 1 abierto, 2 semiabierto).

Preparación: `x5-empaquetar-search.py` genera un archivo con lista explícita
de código/pruebas/contratos y SHA256SUMS, etiquetado 1.0.1 + commit base + hash
de contenido. Es un paquete de trabajo, no una exportación de Git limpio.
En VM-2 se construye la imagen y se ejecutan las pruebas sin red en un
contenedor aislado. Esto todavía no actualiza cna_search ni aplica netem.

Ensayo pendiente: comprobar herramientas y ruta de red reales de S1,
actualizar su imagen desde VM-1 y aplicar el retardo únicamente a su salida
TCP hacia BookStack. Hay que preservar SSH, retirar el retardo al salir,
guardar F7-E5 con timestamps y medir recuperación tras retirarlo. No se
modificará la interfaz host completa ni se declarará PASS sin ejecución real.

## Ejecución preparada del ensayo

Preflight del usuario: tc y nsenter disponibles; ruta hacia VM-1 por eth1
desde S1, IP 172.18.0.5; qdisc noqueue. El PID y la ruta se descubren otra
vez después del perfil para no usar datos de un contenedor anterior.

1. En VM-1, `x5-perfil-manager.py` guarda en memoria las dos variables
   originales, cambia temporalmente BOOKSTACK_TIMEOUT a 1 s y
   RECONCILE_SECONDS a 3600, espera readyz y solicita ejecutar el ensayo
   en VM-2. Restaura las variables al escribir RESTAURAR, al interrumpirse o
   mediante su temporizador de diez minutos. La imagen nueva permanece.
2. En VM-2, `x5-latencia-worker.py` exige ese perfil y la imagen nueva,
   ruta de contenedor y noqueue. Aplica prio/netem con filtro IPv4 a
   VM-1 TCP/443 dentro del namespace de S1. El resto del tráfico usa la
   banda sin retardo. No toca las interfaces host, UFW ni SSH.
3. Ocho búsquedas concurrentes por gateway deben producir fallos 503 JSON,
   timeouts reales con tres intentos y backoff 0,5/1 s de una misma consulta,
   rechazo por límite y apertura del circuito. Se observan métricas,
   número de hilos, healthz y login nativo. El alcance es esa carga, no C2.
4. Se exigen paquetes en el contador netem y rechazo rápido con circuito
   abierto. Se elimina la raíz creada en finally, restaurando noqueue.
   Un proceso de respaldo retira esa raíz a los 180 s si el ensayo queda
   interrumpido; comprueba identidad del namespace y el handle propio.
5. Tras retirar el retardo, se esperan HTTP 200 con página 3/beta, circuito
   cerrado y readyz 200, sin recrear S1. Se mide desde retirar netem hasta
   esa confirmación. Los logs deben mostrar prueba semiabierta y cierre.
6. Volver a VM-1 y escribir RESTAURAR para restaurar el perfil, incluso si el
   ensayo de VM-2 informó error. Guardar ambas salidas de terminal.

Pruebas locales del observador no ejecutan tc. F7-E5 sigue pendiente de
ejecución real. No se afirma que el PASS de preparación sea el de X5.

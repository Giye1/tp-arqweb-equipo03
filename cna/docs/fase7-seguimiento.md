# Fase 7: seguimiento según la guía

Referencia: PDF oficial, sección 6, páginas 14–15 y matriz de página 17.
La Fase 6 cerró con F6-E16; ningún resultado de caos se da por aprobado
solo porque su script exista o por reutilizar una prueba distinta de B5.

| Ítem | Requisitos de la guía | Evidencias | Estado |
|---|---|---|---|
| C1 | X1 matar S1; X2 detener S2 dos minutos y editar 20 páginas; X3 matar worker durante job; X4 apagar VM-2; X5 tc netem 2 s, timeout/backoff/circuit breaker. Cada uno con hipótesis, procedimiento, esperado, obtenido y recuperación medida | F7-E1–E5 / P49–P53 | Cinco ensayos ejecutados y documentados, cinco TXT completos y cinco PNG archivados. X4 conserva la salvedad del 503 transitorio y comprobación posterior. Alerta durante C1 de C3 aún no acreditada |
| C2 | Búsqueda monolito frente a S1 por HTTPS, c=10/c=50; workers de 1 a 3, ráfaga 50 exportaciones; docker stats y htop por nodo; comparación con línea base Fase 4 | F7-E6–E8 / P54–P56 | Completo: cuatro escenarios, 50 jobs con 1/3 workers, JSONL de ambos nodos, seis PNG y análisis reproducible incorporado al LaTeX. S1 bajo carga conserva 429/503, sin afirmar mejora de rendimiento |
| C3 | Grafana RED p50/p95/p99 y profundidad de colas; logs por request_id en gateway/bridge/S1/S2; traza edición→indexación Jaeger/OTel; alerta disparada durante C1 | F7-E9–E12 / P57–P60 | F7-E9 recibida: siete targets up, RED/percentiles, worker y colas reales; tres PNG archivados. F7-E10: edición real correlacionada con request_id 11f451975baf022b0fc666c2c78dd66e en los cuatro componentes; extracto, PNG BookStack y dos PNG Explore archivados; TXT completo ya copiado. S1/S2/puente con SDK ya desplegados y readyz 200; pendientes F7-E11 traza real y F7-E12 alerta. C3 no está completo |
| C4 | Trivy en todas las imágenes con críticos corregidos/justificados; SBOM por imagen versionado; rotación token BookStack sin reconstruir/perder servicio; dos hallazgos nuevos | F7-E13–E14 / P61–P62 | No iniciado |
| C5 | Matriz P26 en adelante; demo de 15 minutos y preparación individual para explicar todos los servicios | Matriz, demo y defensa | No iniciado |

## C1/X1: resultado verificado

- Hipótesis y esperado: al ejecutar `docker kill` sobre el contenedor de
  S1, BookStack mantiene HTTP 200; búsqueda devuelve 503 JSON; Swarm
  recrea S1 y la búsqueda se recupera sin reinicio manual.
- Procedimiento: `cna/deploy/fase7/x1-caida-search-worker.py`, ejecutado
  por el equipo con sudo python3 desde SSH de VM-2. Verifica estado
  inicial y obtiene CA/API key del contenedor existente; la credencial
  permanece en memoria, no en el repositorio ni en la salida.
- Muestra login y búsqueda por HTTPS durante el fallo. El MTTR HTTP usa
  reloj monotónico, desde la invocación de docker kill hasta el fin de
  la primera búsqueda 200 válida con un nuevo contenedor. Incluye la
  duración del comando: es una cota conservadora respecto al instante
  interno de terminación. Registra aparte el estado healthy/readyz.
- No cambia la política de reinicio, no escala réplicas y no fuerza
  una respuesta de Nginx. Si falta un resultado esperado, no imprime PASS.
- Obtenido: PASS final a las 23:43:37,057055 UTC del 14/11/2026.
  Se observaron respuestas search=503 mientras login=200. La primera
  búsqueda 200 con contenedor de reemplazo llegó a los 15,713 s. El
  nuevo contenedor `c37b91001717`, tarea
  `cna_search.1.1j721yyyyi46ba4boeadaqq0y`, quedó healthy y readyz 200
  a los 18,885 s. BookStack mantuvo login 200 en las 26 muestras.
  Resultado conforme a X1; no se declara C1 completo hasta X2–X5.
- Guardar `cna/docs/evidencias/fase7/F7-E1-x1-caida-search.txt` y una
  captura con prompt, comando, marcas UTC, 503, reemplazo y MTTR.
- Incorporado al LaTeX con hipótesis, procedimiento, esperado, obtenido
  y MTTR. Registro completo y PNG recibidos y revisados. La captura se
  trasladó de la carpeta de Fase 6 a Fase 7; su inclusión está preparada
  en el fuente LaTeX para la próxima compilación.

## C1/X2: preparación, sin resultado anticipado

- Guía: detener S2 dos minutos mientras se editan 20 páginas; al volver,
  recuperar los 20 eventos sin pérdida. Evidencia F7-E2, prueba P50/CA-6.
- El equipo creó un token temporal `pruebas-x2` de una cuenta con
  capacidad de crear/editar páginas. No se recibe su valor en el chat,
  no se guarda en Git ni se amplían los roles de las cuentas de servicio.
- `x2-audit-manager.py` se ejecuta en VM-1 con el observador junto a él.
  Verifica por REST el libro Pruebas CNA y crea 20 páginas identificadas
  por un código de ensayo. Las creaciones se procesan antes del fallo.
- Solo después de confirmar esa línea base pausa S2 con cero réplicas,
  verifica la detención de su tarea y mantiene la pausa 120 s. Realiza
  una actualización HTML nativa por página; no reintenta escrituras
  ambiguas ni publica eventos sintéticos.
- El observador temporal utiliza la imagen ya existente de auditoría,
  con su propio límite 128 MiB y 0,25 CPU. Hace SELECT sobre audit_db
  y consulta JetStream sin consumir ni enviar ACK. No lee MariaDB.
  Su healthcheck heredado se desactiva porque no inicia un servidor HTTP.
- Antes de reactivar exige 20 eventos page.updated reales de las 20
  páginas, pendientes para el durable, y cero registros de esos UUID
  en auditoría. Al volver exige 20 registros con UUID, página, actor y
  request_id coincidentes, más ACK confirmado y cola drenada.
- Un temporizador del proceso solicita la restauración a los 120 s.
  Ante error/interrupción se intenta restituir una réplica en finally;
  una interrupción temprana no acredita el ensayo.
- Recuperación: intervalo desde solicitar la reactivación hasta confirmar
  los 20 registros y los ACK; incluye la coordinación del observador.
- Las 20 páginas de prueba se conservan identificadas, sin borrar contenido.
  Resultado final recibido: **PASS X2/F7-E2/CA-6**, 15/11/2026
  00:26:45,121092 UTC. Grupo reutilizado X2-edb040c44d20, 20 ediciones
  y 20 registros confirmados con actor y request_id coincidentes.
  Cola: pendientes 0, sin ACK 0; piso de ACK en secuencia 48.
  Tiempo de recuperación confirmada: 17,816 s, incluida coordinación
  del observador. Extracto recibido guardado e incorporado al LaTeX;
  TXT completo ya archivado; PNG por copiar.

### X3: preparado, pendiente de ejecución

Preflight recibido de VM-2: RAM visible 2,5 GiB, disponible 1,3 GiB;
raíz con 1,6 GiB libres (84 % ocupado); worker S3 healthy.
`x3-export-manager.py` se ejecuta en VM-1 junto a
`x3-export-controller.py`. Reutiliza la imagen desplegada, escala
temporalmente a dos workers y ejecuta un controlador de 128 MiB en VM-2.
Presupuesto previsto: 2240 MiB frente a 2599 MiB visibles; el controlador
verifica los límites reales y RAM disponible antes de crear el job.

Hipótesis: matar el contenedor que procesa un PDF deja el mensaje sin ACK;
otro worker lo reclama tras vencer la reserva y termina el mismo job.
Procedimiento: exportar por gateway el libro existente Pruebas CNA,
identificar `job_running` por request_id, verificar estado running,
enviar SIGKILL mediante Docker Engine y observar la cola y el gateway.
No se introducen esperas artificiales en el servicio ni se modifica contenido.
Resultado esperado: mismo job done, al menos dos intentos, propietario
distinto, job_done en otro contenedor, objeto persistido y mensaje confirmado.
Medición: SIGKILL hasta observar done por gateway, incluido muestreo.
El manager intenta restaurar una réplica en finally y elimina recursos de control.
La evidencia prevista es `F7-E3-x3-export-worker.txt`; no se acredita X3
hasta recibir el resultado real. El controlador temporal usa el socket Docker
para identificar y matar exclusivamente un contenedor de cna_export_worker;
no se incorpora al despliegue permanente.

Primer intento X3 (15/11/2026 01:11:22 UTC): límites 2240 MiB y RAM
disponible 1182 MiB verificados. El controlador falló antes de crear el
job: una función local `http` ocultaba el módulo del mismo nombre.
El manager restauró una réplica. Se renombra la función `request_json`;
se conserva el extracto PRE-F7-X3-error-nombre-http.txt. Ensayo pendiente.

Segundo intento X3: PASS recibido el 15/11/2026 a las 01:15:32 UTC.
Job 946638b7-825e-4c77-9fd3-790d2a2f84d9: running interrumpido por
SIGKILL, done observado por gateway a los 123,789 s. Dos intentos,
otro contenedor 042a00d6f15b, propietario distinto y ACK confirmado.
PDF de 720819 bytes conservado; una réplica restaurada. Extracto
archivado e incorporado al LaTeX; TXT completo y captura por copiar.
X1--X3 verificados; X4--X5 y C2--C5 pendientes.

### X4: preparado, pendiente de ejecución

Consigna revisada en tabla 8: apagar VM-2 completa, mantener BookStack
operativo (CA-5) y comprobar convergencia automática al encender VM-2.
`x4-caida-vm2-manager.py` se ejecuta en VM-1. Antes exige diez contenedores
healthy y cinco endpoints readyz 200. Durante el apagado y recuperación
muestra login nativo HTTPS con TLS 1.3 y certificado verificado.
El usuario apaga solo cna-node1 desde VMware; el script exige nodo Down
y servicios privados inaccesibles. Después de esa confirmación, el
usuario marca Enter y enciende VM-2. Se mide desde esa marca previa:
incluye demora humana, arranque, muestreo y observación de salud.
También se registra desde detectar Down hasta la convergencia.
Al volver se verifican diez tareas Running en VM-2, diez contenedores
healthy, cinco readyz 200 y boot_id distinto. Las especificaciones
de los diez servicios deben ser iguales antes y después. El script solo
crea observadores temporales de lectura (64 MiB), que elimina al salir;
no escala, reinicia, actualiza ni despliega los servicios de aplicación.
No se acredita X4 hasta recibir la ejecución real F7-E4.

Ejecución X4 recibida: 15/11/2026 01:29:13 UTC. Nuevo boot_id
26141676-e0a8-41b6-9126-ee7e5b6a55c4; diez contenedores healthy;
BookStack HTTP 200 en las 70 muestras. Tiempo hasta confirmar snapshot
healthy: 174,870 s desde marca previa al encendido, con demora humana;
215,388 s desde detectar Down. Se conserva el extracto recibido.
Salvedad: aunque los cinco readyz dieron 200 en muestras previas, auditoría
dio 503 en la última. El controlador imprimió PASS usando el snapshot
healthy sin exigir readiness en la última iteración. Se corrige esa condición
y se comprueba el estado actual antes de cerrar el registro. No corresponde
afirmar cinco readyz 200 al final ni repetir el apagado para ocultar el 503.

Comprobación posterior recibida desde VM-1: puertos 8081--8085,
cinco readyz HTTP 200 y status ready, incluido audit-svc. Sin timestamp
en esa salida; no se calcula otro tiempo de recuperación ni se atribuye
el 174,870 s a este instante. X4 documentado en LaTeX con la salvedad,
los diez healthy y las 70 muestras del monolito. TXT completo/capturas
por copiar. X5 y C2--C5 pendientes.

### X5: preparación de las protecciones exigidas, ensayo pendiente

Se revisó S1: había timeout, pero faltaban reintentos HTTP y circuito.
Se implementan tres intentos ante fallos temporales, esperas exponenciales
0,5/1 s, apertura tras dos lecturas agotadas, una prueba semiabierta tras
10 s y límite de dos lecturas simultáneas con rechazo inmediato del exceso.
Todo se configura por variables de entorno; se mantiene TLS y el tratamiento
de páginas no visibles. Logs JSON y métricas permiten observar estas
protecciones. Pasaron 32 pruebas locales de S1, incluidas once de resiliencia.
El aislamiento Windows bloqueaba el socket local de asyncio; la ejecución
completa fuera de ese aislamiento pasó, sin cambios en las VM.

Se prepara imagen 1.0.1 con commit base y hash del contenido, paquete con
lista explícita y SHA256SUMS. Construcción/pruebas Linux en VM-2 y actualización
de S1 desde VM-1 pendientes. No se ha aplicado tc netem ni se acredita F7-E5.
La implementación y pruebas no sustituyen el ensayo de latencia real.

Preparación Linux recibida desde cna-node1: 46 pruebas PASS en 6,267 s;
logs del 15/11/2026 01:49:17 UTC. Imagen disponible en VM-2:
`cna-search-svc:1.0.1-1544840-379b3b71c79e`. Se actualiza la referencia
del manifiesto completo para futuros despliegues. Esto no modifica el stack
activo. Actualización de S1 desde VM-1 y ensayo tc netem pendientes.

Actualización de S1 confirmada desde VM-1 el 15/11/2026 a las 01:51:33 UTC:
imagen 1.0.1-1544840-379b3b71c79e convergida; tres 503 iniciales de readiness
seguidos de comprobación satisfactoria. Métricas: llamadas admitidas 0,
límite 2, circuito cerrado 0. BookStack login HTTP 200. No se aplicó latencia.
Siguiente paso: identificar ruta/interfaz real del namespace de S1 y
disponibilidad de tc/nsenter para limitar el retardo a su tráfico saliente.

Preflight VM-2 recibido: tc /usr/sbin/tc y nsenter /usr/bin/nsenter;
ruta de S1 hacia VM-1 por eth1, src 172.18.0.5, root noqueue.
Se preparan dos scripts: perfil temporal en VM-1 (timeout 1 s y
reconciliación 3600 s, restauración original en finally/temporizador)
y ensayo en VM-2 (netem 2000 ms solo hacia VM-1 TCP/443, namespace de S1).
El ensayo exige logs reales de timeout/backoff/circuito, contadores de
paquetes afectados, límite de concurrencia, sondas, hilos y recuperación.
Limpieza del qdisc en finally y proceso de respaldo a los 180 s.
Pasaron cinco pruebas locales del observador; ninguna ejecuta tc ni
contacta las VM. Pendiente ejecución real F7-E5 y restauración del perfil.

Primer perfil X5 iniciado el 15/11/2026 02:04:43 UTC se cerró inmediatamente
al recibir una línea vacía. Parámetros originales restaurados y readyz 200
a las 02:05:13 UTC; no se recibió ensayo netem. Se exige escribir RESTAURAR
para cerrar el perfil y evitar consumir un Enter sobrante al pegar el comando.

### X5: resultado real y restauración recibidos

Perfil válido iniciado en VM-1: 15/11/2026 02:09:28 UTC.
PASS X5/F7-E5 recibido desde VM-2 a las 02:10:25 UTC: netem real 2 s,
timeouts, tres intentos con backoff 0,5/1 s, circuito y límite verificados
por el script. Logs recibidos muestran rechazos, prueba semiabierta
02:10:23,534667 y cierre 02:10:24,073787 con igual request_id.
26 muestras healthz/login HTTP 200; máximo admitido 2, límite 2;
hilos antes/máximo/después 4/12/4. Recuperación tras retirar netem:
11,526 s, incluido muestreo y prueba semiabierta; mismo contenedor,
sin reinicio durante el ensayo. Alcance: ocho consultas concurrentes,
no prueba de rendimiento C2.

VM-1 recibió RESTAURAR y confirmó parámetros originales restaurados
a las 02:15:05 UTC y readyz HTTP 200 a las 02:15:15 UTC.
Extractos archivados e incorporados a LaTeX. Registros completos y PNG
por copiar. C1 ejecutado/documentado con salvedad X4; C2--C5 pendientes.
La alerta durante un experimento C1 se demostrará con C3; no se acredita ahora.

### Preparación de autenticación C2

VM-1 confirmó /usr/bin/ab y /usr/bin/htop, sin k6. La consulta nativa
no autenticada devolvió HTTP 302 hacia /login; no sirve como medición
de búsqueda. Se prepara c2-autenticar-worker.py para VM-2: verifica
herramientas allí, solicita correo/contraseña web por getpass, obtiene
CSRF del formulario real y exige HTTP 200 con el enlace de la página
de control. Verifica S1 con la clave existente del contenedor, solo
en memoria. Ambas comprobaciones usan TLS 1.3 con CA/nombre verificados
contra VM-1. La sesión se conserva solo en /run/cna-c2 con permisos
root 0700/0600 para la medición posterior, sin contraseña persistida.
La preparación no genera carga ni se acredita como F7-E6.

Preparación recibida desde VM-2 el 15/11/2026 02:59:42 UTC: búsquedas
nativa y S1 HTTP 200 con página 3/beta; autenticación válida y herramientas
disponibles. Sesión privada solo en /run/cna-c2. Extracto archivado.
Se preparan cuatro casos ab (monolito/S1, c=10/c=50), 1000 GET por caso,
mismo generador VM-2 y entrada HTTPS al Nginx de VM-1. El driver valida
Host/autenticación con dos GET de ab antes de cargar; separa estados HTTP
y throughput 200 del total, y descarta cabeceras/cuerpos privados del -v3.
Mantiene rate limiting y límite de S1, con resultados por interpretar.
Un monitor por nodo muestra htop sin argumentos privados y registra
docker stats y CPU/RAM de /proc con fechas UTC. Nada medido aún.

Medición monolito-c10 recibida: 15/11/2026 03:18:37,489449 a
03:19:29,386742 UTC. ab: 1000 completadas, 1000 HTTP 200, cero fallos;
51,767 s, 19,32 req/s (19,3173257 HTTP 200/s); p50 509 ms, p95 675 ms,
p99 765 ms. Postcheck válido. Se conserva este intento con intervalo
completo; hubo otro anterior del que solo se recibió el marcador final
03:17:00,690635. La captura htop recibida marca 03:17:00 y no se asocia
a la segunda medición. Tomar capturas durante la siguiente carga.
Pendientes: monolito-c50 y S1-c10/c50, escalado y consumo correlacionado.

Monolito-c50 recibido: 15/11/2026 03:22:20,828077 a 03:23:09,399752 UTC;
1000 HTTP 200, cero fallos, 48,468 s, 20,63 req/s (20,6321697 HTTP 200/s);
p50 2406 ms, p95 2663 ms, p99 2738 ms. Postcheck válido.
Interpretación preliminar limitada al monolito: pasar c=10 a c=50 aporta
poco throughput y eleva latencia. No se identifica un cuello de botella
concreto sin correlacionar recursos. Pendientes ambos casos S1 y F7-E7/E8.

S1-c10 recibido: 15/11/2026 03:24:48,046080 a 03:25:16,577181 UTC;
1000 completadas, failed requests 0, pero 933 no 2xx: 67 HTTP 200,
225 HTTP 503 y 708 HTTP 429. Duración ab 28,486 s; RPS total 35,10
incluye rechazos, RPS 200 2,3520326. p50 15 ms, p95 1371 ms y p99
1732 ms de todas las respuestas. Postcheck válido. Éxito HTTP 6,7%:
no presentar Failed requests=0 como cero errores ni el RPS total como
capacidad de búsquedas útiles. No se cambiaron protecciones; para
atribuir los 503 a límite/circuito/dependencias hace falta correlación.
Pendiente S1-c50 y consolidación F7-E6; F7-E7/E8 independientes.

S1-c50 recibido: 15/11/2026 03:27:42,428911 a 03:27:59,125505 UTC;
1000 completadas, failed requests 0, pero 968 no 2xx: 32 HTTP 200,
856 HTTP 429 y 112 HTTP 503. Duración ab 16,639 s; RPS total 60,10,
RPS 200 1,9231925; p50 48 ms, p95 4908 ms, p99 5668 ms. Postcheck válido.
Los cuatro escenarios ya tienen resultados recibidos. Capturar resumen
consolidado y copiar TXT/JSON/CSV originales y recursos JSONL de ambos nodos.
No se declara C2 completo: faltan escalado F7-E7 y correlación F7-E8.

Preflight para F7-E7 recibido de VM-2: 2,5 GiB totales, 1,2 GiB disponibles,
raíz 9,8 GiB con 1,4 GiB libres (86%). Se prepara comparación de dos
cohortes reales de 50 PDF de la página 3, con 1 y 3 workers, vía API
privada overlay. Imagen existente; límites a comprobar en vivo y
restauración de una réplica en finally. Sin ejecución ni resultado aún.

F7-E7 recibido el 15/11/2026 03:49:47 UTC. Una réplica: 50/50 done,
0 failed, cohorte 52,856 s, 56,76 jobs/min normalizados. Tres réplicas:
50/50 done, 0 failed, cohorte 32,215 s, 93,12 jobs/min normalizados.
Ambas cohortes observaron 50 done en los primeros 60 s; no afirmar que
se midió throughput sostenido de un minuto. Colas drenadas, una réplica
restaurada. Resultados en /home/arqweb/F7-C2-export de VM-1.
F7-E6 y F7-E7 medidos; falta reunir y correlacionar registros/capturas
de F7-E8 antes del cierre documentado de C2.

### Incidencia de preparación X2

Se crearon las 20 páginas, pero el observador baseline falló al importar
audit_svc desde /observe.py. El experimento no llegó a pausar S2.
Se corrigió el entorno del observador con PYTHONPATH=/app y se agregó
`--reuse-existing`: descubre un único grupo completo de 20 páginas X2,
verifica por REST que conserven el contenido inicial y reutiliza esos
IDs. Los recursos temporales usan un código nuevo de intento para
evitar colisiones con la preparación anterior. El error se conserva
en PRE-F7-X2-error-importacion.txt; todavía no se acredita F7-E2.

Segundo intento: baseline sí confirmó 20 creaciones y consumidor sin
pendientes, secuencia 28. Falló docker inspect del task anterior después
de solicitar la pausa. El bloque finally solicitó restaurar una réplica
el 15/11/2026 a las 00:17:45 UTC. Las ediciones aún no habían empezado.
Se sustituye esa dependencia por consultas actuales de docker service ps:
esperar hasta que no haya tareas activas ni estados desconocidos. El
error se conserva en PRE-F7-X2-error-verificacion-tarea.txt. No se acredita
una pausa de 120 s ni recuperación de 20 eventos con esta salida.

## Consolidación de entregables

Informe publicado en cna/INFORME.pdf, fuentes cna/docs/informe. Configuraciones canónicas C3 en cna/observability; scripts permanecen en deploy/fase7. Matriz P26–P62 editable en docs/matriz-pruebas.csv con pendientes P59–P62. La actualización SDK se verificó incrementalmente; no equivale a otra ejecución F6-E16 limpia. v2.0.0 se reserva al cierre final.

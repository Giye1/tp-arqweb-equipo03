# C2: plan conforme a sección 6.2 de la guía

Pendiente de ejecutar; no se acredita ninguna medición con este plan.

- Comparar búsqueda nativa `/search?term=` frente a S1 `/v2/search`,
  ambas por HTTPS entrando al Nginx de VM-1. Usar igual término y niveles
  de concurrencia 10 y 50. La guía admite k6 (preferido) o ab.
- Verificar que la búsqueda nativa entregue resultados y no una redirección
  al login. Tratar credenciales/cookies como privadas, sin pegarlas en chat.
- Registrar resultados HTTP y búsquedas útiles: no presentar respuestas
  401, 429 o 503 como throughput de búsquedas exitosas. Conservar las
  protecciones y explicar sus efectos en el resultado.
- Medir exportaciones con un worker y tres workers, con ráfagas de 50
  trabajos para comparar completados por minuto. Registrar fallidos y
  pendientes y restaurar una réplica al terminar. Verificar RAM antes de escalar.
- Capturar docker stats y htop de cada nodo durante las pruebas,
  no usar capturas en reposo como evidencia de carga.
- Evidencias: F7-E6 búsqueda; F7-E7 workers; F7-E8 recursos por nodo.
- Tabla e interpretación contra la línea base de Fase 4: 1000 solicitudes,
  c=10, 50,35 req/s y cero failed requests sobre `/login`. Esa ruta difiere
  de las búsquedas de C2: comparación histórica contextual, no un cociente
  de aceleración de la misma operación.

Primero relevar herramientas disponibles, acceso nativo y recursos;
no instalar ni modificar permisos para una prueba antes de conocerlos.

## Ejecución preparada

Autenticación confirmada el 15/11/2026 02:59:42 UTC desde VM-2.
`c2-busqueda-worker.py` ejecuta un caso a la vez con 1000 GET y c=10 o 50.
Antes valida el propio ab con dos GET secuenciales (con uno no imprime
percentiles). Esas dos solicitudes quedan fuera de la medición de 1000.
La dirección de conexión es VM-1; Host y SNI seleccionan el vhost correcto.
No se cambia /etc/hosts ni las protecciones. Los pre/postchecks verifican
CA y nombre TLS; ab registra su protocolo HTTPS negociado. No se afirma
que ab valide el certificado durante cada solicitud, pues carece de opción
CA en su CLI. Se usa igual política sin KeepAlive en ambos objetivos.
La opción -l permite tamaños dinámicos; los estados no 2xx se cuentan aparte.
Con -v3 se cuentan HTTP 200/429/503 sin guardar su salida de cabeceras;
solo se persisten resumen ab, JSON y percentiles CSV. Si el recuento de
estados no coincide con Complete requests no se calcula RPS 200.

`c2-recursos-nodo.py` abre htop y registra docker stats/proc cada nodo.
Su HTOPRC temporal muestra PROC_COMM (nombre sin argumentos), CPU/RAM,
hostname y reloj. No cambia la configuración habitual del usuario.
Las capturas htop se toman mientras el driver anuncia CARGA ACTIVA.
El monitor se cierra con q al terminar las mediciones; los JSONL quedan
en /home/arqweb/F7-C2-recursos. En VM-1 puede no haber contenedores por
ser manager Drain: htop/proc registra sus servicios nativos.

Fuentes técnicas: [opciones de ab](https://httpd.apache.org/docs/2.4/programs/ab.html),
[implementación de Host/SNI y estados de ab](https://github.com/apache/httpd/blob/2.4.x/support/ab.c),
[configuración HTOPRC](https://github.com/htop-dev/htop/blob/main/htop.1.in),
[campos de htop](https://github.com/htop-dev/htop/blob/main/RowField.h).
La guía oficial del TP define el alcance; estas fuentes solo verifican
cómo invocar las herramientas. F7-E6/E8 pendientes de ejecución.

## Escalado de exportaciones F7-E7

Preflight recibido: VM-2 2,5 GiB totales, 1,2 GiB disponibles; raíz con
1,4 GiB libres. `c2-export-manager.py` se ejecuta en VM-1 junto al
controlador. Comprueba presupuesto de límites contra la memoria real
del nodo y una réplica inicial. Ejecuta una cohorte con uno y otra con
tres workers, reutilizando la imagen existente; restaura uno en finally.
El controlador usa 96 MiB: presupuesto esperado a tres réplicas 2400 MiB,
inferior a 2599 MiB visibles; se exige además memoria disponible al empezar.

Cada cohorte envía 50 POST reales (cinco conexiones) a la API de exportación
por la red privada overlay. C2 solo exige gateway/HTTPS para la comparación
de búsquedas; esta cohorte mide el escalado de workers sin el limitador
HTTP del gateway. No se cambia ninguna protección. La fuente es la misma
página 3, formato PDF, y las cuentas de servicio existentes.
Se exige un endpoint ready por cada worker, API ready y cola sin trabajo
previo. Se observan los 50 job_id hasta terminales y se comprueba cola drenada.
Los resultados contienen metadatos de cada trabajo, nunca URLs firmadas.
Se informan duración de cohorte, completados/fallidos, completados observados
en los primeros 60 s y tasa normalizada completados/segundos*60. Esa tasa
no se presenta como throughput sostenido de un minuto. Los archivos de
resultado quedan en /home/arqweb/F7-C2-export de VM-1. F7-E7 aún pendiente.

## C2 cerrado: originales y análisis

F7-E6: cuatro escenarios de 1000 solicitudes, c10/c50. F7-E7: 50/50 done con 1 y 3 workers (52,856/32,215 s); una réplica restaurada. F7-E8: 2164/668 muestras de recursos de VM-1/VM-2 sin errores. Seis capturas incluidas en fase7-c2.tex. Las capturas con sufijo export3 son realmente de un worker según reloj UTC y se rotulan correctamente sin alterar originales.

Análisis: `python cna/deploy/fase7/analizar-c2.py`, desde la raíz. Produce `cna/docs/evidencias/fase7/F7-C2-analisis/resumen.json` y CSV por nodo/contenedor; SHA-256 de fuentes incluido. CPU host ponderada por intervalo previo completo dentro de la carga; memoria puntual MemTotal-MemAvailable; Docker stats por intervalo completo dentro de la carga, réplicas sumadas por servicio. CPU Docker usa un núcleo como 100%; CPU host usa el total de CPU como 100%. No comparar directamente ambas escalas.

No se afirma que S1 sea más rápido: 67/32 HTTP 200 frente a 933/968 rechazos; percentiles incluyen rechazos. Fase 4 midió /login, por lo que es referencia histórica no equivalente. C3-C5 pendientes.

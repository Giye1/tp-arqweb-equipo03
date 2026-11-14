# B2.3 — Exportación: preparación de almacenamiento

Estado actual: API y worker desplegados en VM-2; 16 pruebas Linux
aprobadas. F6-E6/F6-E7 verificadas: job real por gateway, PDF de 701828
bytes, rechazo de la URL al vencer y mismo objeto en bucket privado.
Los pasos siguientes conservan el procedimiento de construcción y
despliegue; sus avisos de pendientes describen la etapa de cada comando.
La revisión conjunta B3/B4/B5 y X3 de Fase 7 siguen pendientes.

1. VM-2, root: `bash preparar-almacenamiento-worker.sh`. Descarga imágenes
   con versiones fijadas y prepara volúmenes locales del worker. Requiere
   tener `imagenes.env` al lado del script. Conservar la salida real.
2. VM-1, root: `bash desplegar-almacenamiento-manager.sh`. Requiere copiar
   esta carpeta completa a VM-1. Crea secretos solamente si no existen y
   añade Redis y MinIO al stack cna. No usa `--prune`; preserva los servicios
   existentes. Los puertos de almacenamiento no se publican todavía.

## API y worker de S3

Empaquetar desde la raíz del repositorio con
`python cna/deploy/scripts/empaquetar-b2.py export`. El archivo resultante
es `tmp/b2-exportacion.tar.gz`; contiene fuentes y build.env con etiqueta
semántica, commit base y hash del contenido. No contiene secretos.

- VM-2: extraer y ejecutar `cna/deploy/b2-export/preparar-worker.sh` con sudo.
  Construye una imagen con dos roles de proceso, API y worker, separados
  por `EXPORT_ROLE`; ejecuta las pruebas Linux sin red.
- Crear en BookStack una cuenta específica con lectura, API y Export content.
  La sección 3.4 exige pedir el archivo a la API nativa de BookStack, cuyo
  controlador comprueba ContentExport. La cuenta de lectura de B4/S1 se
  conserva con su alcance original. Esta segunda cuenta es una elección
  de implementación por privilegio mínimo, no un nuevo requisito docente.
- VM-1: `guardar-token-export-vm1.sh 3` con sudo e interacción privada.
  Verifica exportación Markdown 200 y acceso administrativo 403 antes de
  guardar `cna_bookstack_export_token`. No compartir ID/Secret en el chat.
- VM-1: `desplegar-servicios-manager.sh` inicializa bucket exports privado,
  cuenta MinIO limitada, API y worker con secretos, límites y raíz read-only.
  No publica puertos: la integración del gateway se hará con filtro previo.

### Cierre incremental con la imagen ya construida

1. VM-2: `proteger-export-worker.sh` extiende de forma persistente el filtro
   existente a 8083/9000/9001, solo VM-1; guarda marcador export-ready.json.
2. BookStack: crear rol/usuario específico con API, lectura y Export content,
   y generar su token. No copiarlo al repositorio ni al chat.
3. VM-1: `terminar-exportacion-manager.sh 3` pide el token si no existe,
   inicializa el bucket/cuenta, despliega API/worker y habilita el gateway.
   El init de MinIO requiere el marcador privado antes de permitir publicar.
4. VM-2: `evidencia-curl-worker.sh 3 pdf` realiza POST 202, consulta estados,
   descarga real con curl, valida contenido/tamaño y espera como máximo
   65 segundos para comprobar rechazo 403 tras el vencimiento. Usa secretos
   en archivos privados efímeros de /run, con limpieza al salir; no imprime
   API key ni firma de la URL. Guardar resultado como F6-E6, no anticiparlo.
5. F6-E7: preparar acceso privado con `preparar-consola-worker.sh`, abrir
   túnel SSH por VM-1 a VM-2:9001, ingresar en la consola y capturar el
   objeto del job en exports. No capturar la contraseña ni su archivo.

El paquete de cierre conserva la etiqueta de la imagen de aplicación ya
construida y solo cambia scripts/configuración de despliegue, no el código
de la imagen. El despliegue incremental por etapas todavía no acredita
F6-E16 (despliegue completo desde repositorio limpio con un comando).

### Comportamiento implementado

`POST /v2/exports` devuelve 202 y job_id, y exige Idempotency-Key del
contrato A3. Lua crea conjuntamente el estado, la entrada de Redis Streams
y el evento de outbox. API y worker solo comparten los datos de S3.
El worker llama a `/api/pages/{id}/export/{format}` o al equivalente de
libros, con TLS verificado y X-Request-ID, y sube el archivo a MinIO antes
de confirmar done. Al confirmar, estado, evento export.completed y ACK
se actualizan conjuntamente en Redis. Un worker muerto deja su mensaje
pendiente: XAUTOCLAIM permite recuperarlo tras la reserva de 120 s.
El trabajo activo se limita a 90 s; cinco reservas fallidas terminan en
failed en vez de quedar running indefinidamente. La prueba real X3 se
reserva para Fase 7; no se presenta como obtenida por los tests locales.

Los eventos export.requested/export.completed conservan request_id y se
publican con PubAck antes del ACK del outbox. La clave de objeto es estable
por job. La URL prefirmada se guarda con el resultado y expira a los 60 s;
consultar el estado no prolonga su vigencia. El gateway deberá conservar
la ruta pública `/exports/{objeto}` sin reescribirla y el Host original
para mantener válida la firma. Los ejemplos A3 con `/objects/` no fijan
ese prefijo: el esquema exige dominio api.bookstack.local y HTTPS.

Requisitos comunes: /healthz, /readyz, /metrics, contador por código,
histograma, logs JSON a stdout y propagación de X-Request-ID. Los errores
se redactan; nunca se imprime la credencial ni el cuerpo de error nativo.
`GET /v2/exports/{job_id}` cumple los esquemas queued/running/done/failed.
El worker expone sondas/métricas, pero no la ruta pública de creación.

Presupuesto con API y un worker: 1280 + 128 + 192 = 1600 MiB. Todavía
faltan medios y observabilidad; no se afirma que entren sin medirlos.

Redis usa AOF con appendfsync always, autenticación y política noeviction.
El tmpfs de /tmp se declara como montaje largo en volumes para Swarm;
no usar la clave corta de servicio tmpfs, que no dio el montaje requerido
en el despliegue real. La raíz permanece de solo lectura.
El estado y la cola serán de S3; no se usarán las bases de S1/S2 ni MariaDB.
MinIO usa un volumen propio; los buckets/credenciales limitadas de S3 y S4
se configurarán antes de entregar acceso a esos servicios. Las credenciales
administrativas solo están previstas para inicialización, nunca para la API.
La consola y las URLs prefirmadas por gateway se incorporarán con S3.

Presupuesto inicial adicional: Redis 128 MiB y MinIO 256 MiB. Sumado a
los límites existentes (896 MiB), son 1280 MiB. No es el presupuesto final:
faltan API, worker y medios. VM-2 reporta ahora 2,5 GiB visibles y 1,6 GiB
disponibles en reposo; conservar margen para SO/Docker y medir bajo carga.

Redis se obtiene de su imagen oficial. Quay devolvió 401 al intentar
descargar MinIO; se sustituyó esa descarga por imágenes locales de MinIO y
mc, construidas sobre Debian slim con los binarios oficiales de las
publicaciones de GitHub. Las descargas y los hashes publicados se
verificaron desde Windows; BuildKit exige los mismos SHA-256 mediante
ADD --checksum. No se compila código Go. Los secretos se leen en arranque,
los procesos usan UID 10001 y las imágenes mantienen etiquetas explícitas.
La construcción y ejecución de estas imágenes en VM-2 aún debe confirmarse.
Fuentes de las versiones MinIO:
- https://github.com/minio/minio/tree/RELEASE.2025-09-07T16-13-09Z
- https://github.com/minio/mc/tree/RELEASE.2025-08-13T08-35-41Z

Hashes fijados, publicados por los proyectos:
- https://github.com/minio/minio/releases/download/RELEASE.2025-09-07T16-13-09Z/minio.linux-amd64.RELEASE.2025-09-07T16-13-09Z.sha256sum
- https://github.com/minio/mc/releases/download/RELEASE.2025-08-13T08-35-41Z/mc.linux-amd64.RELEASE.2025-08-13T08-35-41Z.sha256sum

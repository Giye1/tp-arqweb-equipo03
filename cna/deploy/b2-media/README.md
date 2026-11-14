# B2.4 — Medios (S4)

Estado: implementación local y scripts preparados. La evidencia real F6-E8
solo se aprueba después de recibir su resultado desde el laboratorio.

## Procedimiento

1. Empaquetar: `python cna/deploy/scripts/empaquetar-b2.py media`.
2. Copiar `tmp/b2-medios.tar.gz` a ambas VM y extraerlo en `~/tp2-b2-s4`.
3. VM-2: `sudo bash ~/tp2-b2-s4/cna/deploy/b2-media/preparar-worker.sh`.
   Construye la imagen, ejecuta tests Linux sin red y extiende el filtro
   persistente de Docker/UFW: 8084 solo desde VM-1 por ens37.
4. VM-1: `sudo bash ~/tp2-b2-s4/cna/deploy/b2-media/desplegar-manager.sh`.
   Crea bucket media privado, cuenta exclusiva de ese bucket y secretos;
   despliega S4, espera readyz y agrega sus rutas al gateway. Conserva S1/S3.
   La inicialización de MinIO usa el límite corregido de 256 MiB y runtime
   Go acotado para evitar repetir el límite insuficiente observado con S3.
5. VM-2: `sudo bash ~/tp2-b2-s4/cna/deploy/b2-media/evidencia-worker.sh`.
   Curl sube una imagen de control PNG de 640x480 con referencia a página 3,
   consulta metadatos, descarga original/miniatura y verifica la miniatura
   320x240, request_id, idempotencia y evento real confirmado en JetStream.
   Guardar salida/captura como F6-E8. La imagen es una fixture de prueba;
   no se presenta como una imagen extraída del monolito.

## Cumplimiento implementado

- Contrato A3: POST multipart HTTP 200, Idempotency-Key requerida, GET de
  metadatos/original/miniatura y errores uniformes. PNG/JPEG/WebP hasta
  10 MiB y 20 millones de píxeles. Firma y dimensiones se verifican.
- Miniatura PNG con proporción conservada, máximo 320x320. Una subida
  se procesa por vez para acotar la memoria de decodificación. El original
  se conserva sin modificar. No se aceptan SVG.
- Estado externo en bucket media, con credencial diferente de S3. No usa
  Redis ni PostgreSQL ni MariaDB. La referencia opcional a página se
  autoriza por la API REST nativa con la cuenta de lectura existente.
- Registro durable: reserva con fingerprint, originales y miniatura y luego
  commit ready. La misma Idempotency-Key reanuda una subida interrumpida;
  otro contenido con esa clave devuelve 409. Escrituras condicionales S3
  evitan reemplazar el registro concurrentemente. Metadatos internos no se
  exponen en el JSON público. Las claves de objeto no usan rutas del usuario.
- Outbox en el registro ready: media.uploaded tiene event_id estable,
  se publica con PubAck y solo después se marca published. Un reinicio o
  pérdida de ACK puede repetirlo; NATS y S2 conservan idempotencia.
- /healthz, /readyz (MinIO y NATS), /metrics con contador por código e
  histograma; logs JSON stdout con cinco campos; X-Request-ID HTTP/evento.
- Imagen multi-stage slim, UID 10001, raíz solo lectura, /tmp temporal de
  32 MiB, healthcheck, CPU 0.5 y RAM 320 MiB. Presupuesto de servicios
  desplegados con un export-worker: 1920 MiB, inferior a 2,5 GiB visibles.
  Esta suma no demuestra capacidad bajo carga ni incluye observabilidad
  o tres export-workers, que se dimensionarán para Fase 7.

## Pruebas y límites

15 tests propios cubren formatos, miniatura, firma, tamaño/píxeles,
contrato multipart, referencia privada, persistencia mediante recreación
del adaptador, reanudación de subida, outbox e idempotencia. La suite local
completa incluye además S1/S2/S3/puente. Son pruebas con dobles de MinIO;
no sustituyen las verificaciones reales de F6-E8 ni la revisión B3/B4/B5.

Fuentes: contrato `cna/contracts/media-svc.openapi.yaml`, consigna 5.2,
[Pillow thumbnail](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.Image.thumbnail),
[escritura condicional S3](https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html).

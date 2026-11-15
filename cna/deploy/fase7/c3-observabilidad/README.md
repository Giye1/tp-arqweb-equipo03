# C3: procedimientos y registro de observabilidad

**Estado actual:** F7-E9 y F7-E10 verificadas. SDK/Jaeger desplegados y listos; faltan edición real F7-E11 y alerta F7-E12. Configuraciones canónicas: [cna/observability](../../../observability/README.md). Los apartados siguientes conservan la secuencia de preparación y sus incidencias; no son todos pendientes actuales.

Paso 1: Prometheus y Grafana OSS como contenedores auxiliares Compose en VM-1, sin modificar Drain del manager ni la ubicación de los servicios CNA. Puertos 3000/9090 ligados a loopback; acceso administrativo por túnel SSH. Límite total 768 MiB (Grafana 512 MiB y Prometheus 256 MiB), retención Prometheus 2 días/256 MB, volúmenes persistentes y logs limitados. Contraseña elegida por Sofía fuera del repositorio.

Esta base aún NO acredita F7-E9: faltan worker, profundidad de cada consumidor/cola del broker y las evidencias finales. Tampoco acredita F7-E10–E12. Los contadores HTTP existentes incluyen healthz/readyz/metrics; se debe explicar o ajustar esa instrumentación antes del tablero final. No inventar ceros para destinos caídos.

Restante: recolector privado de colas (NATS durables/DLQ y Redis de exportación), recolección worker, logs centralizados por request_id en gateway/bridge/S1/S2, OpenTelemetry SDK/exportación real en edición→indexación y Jaeger, regla de alerta disparada durante un ensayo C1. Debe comprobarse que la misma operación y contexto atraviesan los cuatro componentes, sin simular trazas ni pegar logs de operaciones distintas. Versionar las configuraciones, reunir E9–E12 y recién entonces cerrar LaTeX/commit con Sofía.

Fuentes oficiales consultadas el 15/11/2026:
- https://prometheus.io/download/ (3.16.0)
- https://prometheus.io/docs/prometheus/latest/installation/
- https://grafana.com/grafana/download?edition=oss&platform=docker (13.3.1)
- https://grafana.com/docs/grafana/latest/setup-grafana/configure-docker/

## Ajuste de memoria durante preparación

Grafana registró 10 reinicios con límite de 256 MiB, aunque /api/health respondía. OOM=false del estado actual no demuestra la causa histórica. Se incrementa Grafana a 512 MiB, conservando volúmenes y credencial; resta verificar estabilidad y login. Este incidente no acredita F7-E9 ni se atribuye a contraseña incorrecta.

## Paso 2: colas y worker, preparado para ejecutar

En VM-2: `preparar-colas-worker.sh` ejecuta tres pruebas aisladas con la imagen existente S3 y agrega 8086 al filtro persistente UFW/DOCKER-USER solo desde VM-1. No publica nada en este paso.
En VM-1: `desplegar-colas-manager.sh` crea el stack auxiliar cna_obs (96 MiB, no root, read-only), reutilizando esa imagen y cargando collector.py como Docker config con hash. Los secretos existentes NATS/Redis se montan por nombre y nunca se imprimen. No se modifica el stack cna ni sus réplicas. Luego valida Prometheus, lo reinicia y permite recargar el tablero desde disco.

El recolector consulta stream_info/consumers_info de los tres streams de NATS y XINFO GROUPS de export:jobs/export:outbox; no usa fetch, ACK ni comandos de escritura. Profundidad NATS = num_pending + num_ack_pending por durable; Redis = lag + pending por grupo. Archivo retenido no equivale a backlog. Lag desconocido o dependencia ausente produce 503, no un cero inventado. La DLQ conserva al menos el ensayo anterior de F6-E13; no interpretarlo como alerta nueva.

El endpoint /worker-metrics descubre las tareas de cna_export_worker y preserva sus contadores/histogramas con etiqueta worker por IP. No publica el propio worker. Sus histogramas son HTTP y no miden la exportación en segundo plano. Las consultas del tablero agrupan por service y conservan esta distinción. Tres pruebas locales pasaron; resta ejecución Linux y verificación real del equipo.

Fuentes: https://docs.nats.io/learn/jetstream/pull-consumers y https://redis.io/docs/latest/commands/xinfo-groups/.

## F7-E9 recibida y base de F7-E10

Sofía confirmó siete targets up sin errores y aportó tres PNG con RED HTTP, p50/p95/p99, NATS por durable y Redis por grupo, DLQ=1 histórica y archivo retenido separado del backlog. Evidencias F7-E9-grafana-*.png y F7-E9-targets-extracto.txt archivadas; no se inventa timestamp UTC del comando recibido.

Para F7-E10 se prepara Loki 3.7.0 como servicio auxiliar VM-1, puerto solo loopback 3100, usuario 10001, límite 256 MiB y retención 24 h, sin usar MinIO/Redis de negocio. Presupuesto auxiliar VM-1: 1024 MiB. No se ha desplegado todavía. Pendiente enviar/agregar logs y encaminar el webhook real por una entrada interna de Nginx, que actualmente se omite al llamar directamente a VM-2. No atribuir el request_id de una consulta posterior a la edición si son operaciones distintas.

Fuentes oficiales: https://grafana.com/docs/loki/latest/setup/install/docker/ y https://grafana.com/docs/loki/latest/reference/loki-http-api/; configuración base https://raw.githubusercontent.com/grafana/loki/v3.7.0/cmd/loki/loki-local-config.yaml. BookStack permite restringir los destinos de Webhooks mediante ALLOWED_SSR_HOSTS; debe verificarse la configuración real si se cambia el destino, sin desactivar protecciones de forma global: https://www.bookstackapp.com/docs/admin/security/.

`instalar-loki-vm1.sh` valida configuración antes de iniciar Loki, conserva los volúmenes y reinicia solamente Grafana para provisionar la nueva fuente. No cambia aún Nginx ni el endpoint del webhook. C3 y F7-E10 siguen pendientes.

## Loki instalado y preparación de correlación

Sofía confirmó Loki ready y Grafana database=ok. El aviso de volumen precreado se resuelve declarando loki_data external:true; se conserva su nombre cna_observabilidad_loki_data. No se borran datos.

`instalar-correlacion-vm1.sh` valida cinco pruebas de logs, prepara un server Nginx en loopback 127.0.0.1:9085 para el mismo webhook y un receptor de ingesta Loki en la IP host-only VM-1:9088, accesible solo desde VM-2 y VM-1 por ACL Nginx y UFW. No se publica Loki, su API de consulta ni borrado; 3100 queda loopback. Nuevo conf respaldado y nginx -t antes de recargar, con restauración del archivo si falla validación/recarga. Conserva rutas TLS públicas y comprueba /login 200.

Se conserva la URL original privada y se genera bookstack-webhook-gateway-url.txt con el mismo token en /home/arqweb/.cna-private/. El script NO cambia el Webhook de BookStack. Si existe ALLOWED_SSR_HOSTS explícita, se informa solo su presencia para revisar el alcance si hiciera falta, sin imprimirla ni desactivar controles globales. La configuración nueva usa access log con $uri (sin query); desactiva el error log de estas dos entradas internas para no registrar tokens de la URL en mensajes crudos de proxy. Los errores HTTP siguen siendo observables por código y request_id.

`instalar-agente-logs.sh` usa un servicio/timer systemd local cada 5 s: VM-1 lee solo access log JSON del gateway; VM-2 lee stdout de cna_bridge, cna_search y cna_audit mediante comandos Docker fijos. El proceso necesita privilegio local para esos archivos/API, con MemoryMax 96 MiB, CPUQuota 20%, ProtectSystem=strict/ProtectHome y estado propio. No se monta docker.sock dentro de Loki/Grafana. No almacena contraseñas.

Solo se envían campos permitidos (timestamp, service, level, request_id, mensaje de tipo identificador y metadatos HTTP/trace válidos); se excluyen payload, cookies, tokens y query. No genera ni reemplaza request_id. Las posiciones avanzan tras HTTP 204 de Loki; una caída puede reintentar un lote. Es telemetría acotada: no se garantiza entrega durable si un contenedor es eliminado o rota el fichero antes del sondeo; se detecta exceso de lote y no se afirma ausencia de pérdida histórica. Los agentes no modifican eventos ni datos de negocio.

Prueba de instalación: POST {} sin token por 9085 debe dar 401 con request_id coincidente gateway/bridge y sin crear eventos. No acredita F7-E10: falta agente VM-2, cambio manual del endpoint y una edición real observada en los cuatro servicios por el mismo request_id. El nuevo destino agrega el tramo del gateway que antes se omitía; no reutilizar IDs de consultas posteriores como si fueran la edición.

## Agentes confirmados y siguiente ensayo F7-E10

Sofía ejecutó preparación de correlación en VM-1: cinco pruebas OK; Nginx validó y se recargó con respaldo /var/backups/cna-c3-correlacion.nac3vdl4; allowlist SSR explícita ausente; POST sin token dio 401 con request_id coincidente; un log confirmado; login 200. VM-2: timer active, batch_confirmed records=7, pico de memoria 21,4 MiB. No se demuestra aún edición real ni F7-E10 completa.

Siguiente acción manual: en el Webhook existente cambiar solamente el origen http://192.168.145.130:8085 por http://127.0.0.1:9085, conservando ruta/token/selección page_create/page_update/page_delete. No duplicar Webhooks. La nueva URL ya está en archivo privado de VM-1 y no debe adjuntarse. No editar página hasta iniciar el observador.

`observar-correlacion-vm1.py` consulta únicamente Loki local; espera un nuevo POST 202 por el gateway y exige el mismo request_id en event_published del puente, event_applied de S1 y event_recorded de S2. No acepta IDs diferentes ni sondas HTTP como procesamiento. Tres pruebas locales OK. El usuario debe editar realmente la página de prueba mientras observa; guardar salida por tee y captura Grafana Explore con LogQL entregado. No genera Webhooks ni publica mensajes sintéticos; no acredita trazas/alerta por estos logs.

Sofía confirmó que guardó el endpoint del Webhook existente con el origen local de Nginx (sin recibir su token). Inicia ahora el ensayo manual con observar-correlacion-vm1.py; resultado F7-E10 todavía pendiente. No fue necesario restablecer contraseñas ni crear usuarios: ingresó con Admin.

Ensayo F7-E10 recibido: 15/11/2026 14:12:44.557202 UTC, mismo request_id 11f451975baf022b0fc666c2c78dd66e en gateway POST 202, bridge event_published, search event_applied y audit event_recorded. Sofía editó manualmente página 3 (revisión 6 por Admin) conservando beta. Extracto y captura de edición archivados; faltan TXT completo y captura Explore. No atribuir a estos logs una traza OpenTelemetry ni una medición de latencia de edición.

## F7-E10 visual recibida y preparación F7-E11

Sofía aportó dos capturas Grafana Explore/Loki filtrando el request_id real de edición; total cinco registros: S1 event_applied, S2 event_recorded, puente event_published y http_request, gateway POST 202. Se archivaron como F7-E10-loki-consulta.png y F7-E10-loki-operacion.png; coincide con el extracto recibido. Pendiente transferencia del TXT completo desde VM-1.

Jaeger 2.23.0 se prepara según configuración oficial v2 con SDK OpenTelemetry como emisor futuro. Contenedor auxiliar en VM-1, 384 MiB/0,5 CPU, puertos 16686 (UI/API) y 4318 (OTLP HTTP) solo loopback, sin pprof, HotROD, muestreo adaptativo ni componentes que no pide C3. In-memory acotado a 1000 trazas; es transitorio y se deben exportar JSON/captura de la traza antes de reinicios. No se genera ninguna traza sintética. No se afirma F7-E11 hasta instrumentar y observar la edición real con propagación de contexto y duraciones medidas.

`instalar-jaeger-vm1.sh` verifica recursos, arranca Jaeger, confirma API, agrega solo /v1/traces a la entrada Nginx privada 9088 ya restringida a VM-1/VM-2 (sin exponer consulta Jaeger), hace nginx -t con respaldo/restauración de conf y comprueba BookStack login 200. No cambia aún imágenes CNA ni endpoint del Webhook. Presupuesto de contenedores auxiliares VM-1: 1408 MiB; agente host tiene un máximo separado de 96 MiB. La observación actual no prueba persistencia de trazas tras reiniciar Jaeger.

Fuentes primarias consultadas: https://www.jaegertracing.io/docs/2.23/getting-started/ ; https://raw.githubusercontent.com/jaegertracing/jaeger/v2.23.0/cmd/jaeger/config.yaml ; https://opentelemetry.io/docs/languages/python/instrumentation/ ; https://opentelemetry.io/docs/languages/python/propagation/ . SDK 1.45.2 compatible con API ya fijada: https://pypi.org/project/opentelemetry-sdk/1.45.2/ . Implementación de los emisores aún pendiente.

### Corrección del chequeo de Jaeger v2

El primer despliegue contestó 404 a /api/services (ruta heredada); no alcanzó el paso de modificar Nginx. También aparecieron errores de auto-exportación de telemetría interna hacia localhost:4317, mientras el receptor configurado es OTLP HTTP:4318. Se corrige el instalador a /api/v3/services, conforme al IDL oficial de QueryService v3, y se desactiva SOLO la autoexportación del proceso Jaeger con OTEL_TRACES_EXPORTER=none y OTEL_TRACES_SAMPLER=always_off en el contenedor Jaeger. No se aplican estas variables a los emisores de negocio ni se desactiva el pipeline receptor/storage de Jaeger. No abrir 4317 ni cambiar firewalls para silenciar una autoexportación innecesaria. Requiere recrear Jaeger al aplicar Compose; no hay trazas de aplicación acreditadas aún. Pendiente ejecución de la corrección por Sofía.

Fuentes: https://github.com/jaegertracing/jaeger-idl/blob/main/proto/api_v3/query_service.proto ; https://opentelemetry.io/docs/languages/sdk-configuration/general/ ; https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/ .

## Base Jaeger confirmada e instrumentación preparada

Sofía confirmó /api/v3/services -> {"services":[]}, Nginx validado y respaldo /var/backups/cna-c3-jaeger.04vxaub7, /login HTTP 200 y Jaeger 2.23.0 activo con publicaciones loopback 4318/16686. Sin trazas de aplicaciones todavía. No confundir puertos EXPOSE de la imagen listados por docker ps con publicaciones host.

Implementación preparada: audit_svc/telemetry.py utiliza API/SDK y exportador OTLP HTTP 1.45.2, opt-in mediante OTEL_EXPORTER_OTLP_TRACES_ENDPOINT (ausente -> NoOpTracer). Batch acotado 256/64 y exportación asíncrona; no registra payloads, tokens, queries, SQL ni str(exception). Captura solo tipo de excepción. Jaeger tiene su autoexportación desactivada, pero los emisores tendrán su endpoint explícito y sampler ParentBased(ALWAYS_ON).

Puente: span real webhook.receive; bridge.inbox.transaction incluye commit; columna nullable traceparent en bridge_outbox vía ALTER TABLE ADD COLUMN IF NOT EXISTS permite conservar contexto ante publicación diferida/reinicio, sin alterar el sobre A3 ni perder registros. El publicador crea nats.publish con padre persistido y envía traceparent en las cabeceras de JetStream, conservando Nats-Msg-Id. S1/S2 extraen contexto para nats.consume; S1 registra transacción de indexación, lecturas HTTP reales al REST nativo y ACK; S2 registra transacción de auditoría y ACK. asyncio.to_thread propaga el contexto hasta el hilo. Los logs JSON añaden trace_id/span_id válidos dentro de esos tramos. Las operaciones de readiness, carga inicial y reconciliación no generan spans REST de mantenimiento.

Alcance honesto: la traza empieza al recibir el Webhook de la edición; no se agregan spans inventados dentro del PHP del monolito, en Nginx ni dentro del servidor NATS. nats.publish mide la llamada del productor y PubAck; la separación hasta consume muestra espera/entrega, sin fingir un span de ejecución del broker. Las llamadas REST al monolito se miden desde S1. Se debe explicar este alcance en F7-E11 y mostrar una edición real, no usar los spans del test en memoria como evidencia de despliegue.

64 pruebas locales pasaron (auditoría, puente, búsqueda, resiliencia y cinco pruebas SDK). Verifican propagación después de outbox durable, dos consumidores con mismo trace_id y padres correctos, contexto en hilo, handler HTTP real, ausencia de query/secretos en atributos y restauración del contexto ante errores. También conservan idempotencia, ACK y contratos existentes. La ejecución posterior en Linux y el despliegue constan en los apartados siguientes.

`empaquetar-trazas.py` enumera código/contratos/locks/tests y tres Dockerfiles multi-stage/no root/healthcheck. Fija nuevas etiquetas 1.1.0 + commit base + hash de fuentes, sin afirmar que el árbol de trabajo esté comprometido. `preparar-trazas-worker.sh` comprueba 512 MiB RAM disponible y 768 MiB disco libre, construye las tres imágenes secuencialmente con caché común y prueba cada una en contenedor aislado network=none, read-only, 192 MiB y 0,5 CPU. No borra imágenes/volúmenes, no publica puertos ni actualiza servicios. La posterior actualización debe preservar límites, secretos y volúmenes y esperar readiness antes de una nueva edición.

## Imágenes Linux confirmadas y actualización preparada

Resultado recibido de Sofía: auditoría 19 pruebas OK, puente 18 OK, búsqueda 51 OK; son 88 ejecuciones entre imágenes (con pruebas compartidas repetidas), no 88 casos únicos. Etiquetas 1.1.0-f52dbd6-65e9ef98f880 listas en VM-2; disco raíz 8,2/9,8 GiB, 1,1 GiB libres (89%). Original adjunto archivado PRE-F7-C3-trazas-construccion.txt. Los spans de ese archivo son pruebas aisladas en memoria, no F7-E11 real.

`actualizar-trazas-manager.py` se prepara para VM-1 con metadatos públicos trazas-build.env. Verifica checksums, nodo, API Jaeger v3 y OTLP mediante lote protobuf vacío (cero spans), respalda especificaciones en carpeta privada, actualiza puente/auditoría/búsqueda secuencialmente sin resolver registro, stop-first para respetar RAM y rollback ante fallo. Habilita solo OTEL_EXPORTER_OTLP_TRACES_ENDPOINT apuntando a la entrada privada Nginx de VM-1. Espera /readyz real de cada servicio; conserva Resources, Secrets y Mounts. Comprueba /login 200 al final. No se modifican páginas ni se generan eventos de negocio. La ejecución posterior fue satisfactoria y los pines públicos se incorporaron al manifiesto completo; F7-E11 sigue pendiente de una traza real.

Consolidación: salida original de despliegue archivada PRE-F7-C3-trazas-despliegue.txt. Puente, S2 y S1 con OTLP y readyz 200; login BookStack 200; límites/secretos/montajes conservados. El informe se trasladó a cna/docs/informe y se publica cna/INFORME.pdf. No se acredita F7-E11 hasta observar una edición nueva.

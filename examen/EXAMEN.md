# Arquitectura Web 2026 · Variante B

`notify-svc` administra suscripciones, consume eventos de página de
BookStack desde JetStream y envía webhooks firmados. PostgreSQL conserva
entregas, intentos, reintentos pendientes y el outbox para DLQ.

- [Contrato OpenAPI](contratos/notify-svc.openapi.yaml)
- [ADR-011 · Persistencia y entrega de webhooks](adr/ADR-011.md)
- [Formato y secuencia del webhook saliente](contratos/WEBHOOK.md)
- [Registro de uso de IA](USO-IA.md)

## API y operación

| Ruta | Comportamiento |
|---|---|
| `POST /v2/subscriptions` | Acepta `target_url` y `events`. Devuelve `201` con UUID y secreto, y cabecera `Cache-Control: no-store`. |
| `GET /v2/subscriptions` | Lista las suscripciones activas con `id`, `target_url` y `events`. |
| `DELETE /v2/subscriptions/{id}` | Desactiva la suscripción, cancela las entregas pendientes y conserva el historial. Devuelve `204` para un registro existente. |
| `GET /v2/subscriptions/{id}/deliveries` | Lista `event_id`, `state`, `attempts` y `last_http_status` por entrega, incluso tras una baja. Devuelve `404` para un UUID desconocido. |
| `GET /healthz`, `GET /readyz` | Sondas internas. La segunda exige PostgreSQL y el consumidor JetStream inicializado. |
| `GET /metrics` | Métricas internas `notify_deliveries_total{result}` por intento completado y `notify_delivery_latency_seconds`. |

Se admiten `bookstack.page.created`, `bookstack.page.updated` y
`bookstack.page.deleted`. La API rechaza listas vacías o repetidas,
URLs fuera de HTTP(S), credenciales embebidas, fragmentos y destinos no
públicos. El modo explícito `NOTIFY_ALLOW_PRIVATE_TARGETS=1` permite
receptores privados en el laboratorio. El gateway de pruebas y los puertos
auxiliares de Compose se publican en puertos dinámicos de loopback.

La configuración del servicio incluye `NOTIFY_DATABASE_URL`,
`NOTIFY_ENCRYPTION_KEY`, `NOTIFY_NATS_URL` y `NOTIFY_WORKERS`
(predeterminado 8, rango 2 a 32). La clave Fernet debe conservarse en
cada reinicio. Las rutas de suscripción se prueban sin autenticación
propia en el laboratorio. El gateway y Prometheus versionados reservan el
upstream privado `192.168.95.129:8087` para el posterior despliegue en VM2.

Cada resultado de envío genera una línea JSON con `event_id`,
`subscription_id`, `attempt`, `duration_seconds`, `result` y
`http_status`. El proceso conserva en la base un intento interrumpido si
una caída impide emitir su resultado. Las métricas agregan por resultado y
no usan identificadores de eventos o suscripciones como etiquetas.

## Automatización y resultados

En un runner Linux con Python 3.13, Make y Docker Compose:

```bash
make examen-test
make examen-e2e
bash examen/verificar.sh
```

Make instala automáticamente las dependencias en un entorno virtual
ignorado por Git. E2E levanta un proyecto Compose de nombre aleatorio,
genera valores de prueba, usa puertos de loopback asignados por Docker
y elimina solamente los recursos de ese proyecto al terminar. Ante un
fallo guarda los logs y el estado de la red en `resultados/diagnosticos/`
antes de retirar el proyecto.

Si la VM requiere sudo para acceder a Docker, autenticarlo en la misma
terminal. Solo los comandos de Docker se elevan:

```bash
sudo -v
make examen-test
NOTIFY_DOCKER_SUDO=1 make examen-e2e
bash examen/verificar.sh
```

El verificador genera `resultados/verificacion.json` con el vínculo entre
R1–R5, T1–T4 y los casos JUnit. Los informes faltantes y las pruebas
omitidas impiden aprobar la verificación. GitHub Actions publica el
artefacto `resultados-examen`.

- [Captura de evidencias operativas](evidencias/README.md)
- [Preparación del despliegue Swarm](../cna/deploy/notify/README.md)

## Resultados de aceptación · 2 de diciembre de 2026

| Suite | Entorno del informe | Aprobadas |
|---|---|---:|
| Unitarias y regresión | Local | 100/100 |
| Gateway | Docker Compose | 2/2 |
| Entregas | Docker Compose | 8/8 |
| **Total** | | **110/110** |

Los tres informes JUnit registran cero errores, fallos y omisiones.
`examen/verificar.sh` devolvió 0 y `resultados/verificacion.json` registra
R1–R5 y T1–T4 como aprobados. El SHA-256 de cada informe coincide con
el valor del verificador. Los archivos de evidencia local están en
`resultados/`.

La salida de consola reportada por el operador registró una diferencia
de **0,173 s** entre las recepciones de T3. El JUnit confirma la aprobación
del caso y guarda su duración total. La medición puntual se emite por
consola. La ejecución de GitHub Actions queda pendiente.

# Arquitectura Web 2026 · Variante B

- Estudiante: Guillermo Tobias Gonzalez Gimenez
- Equipo de origen: 03
- Variante B: Webhooks Salientes Firmados (notify-svc)
- Commit base: `3d9aefbcc65c2a7bad04dfdaf4213e03469b6b6c`
- Rama de entrega: `Primer-Final-CNA`

`notify-svc` administra suscripciones, consume eventos de página de
BookStack desde JetStream y envía webhooks firmados. PostgreSQL conserva
entregas, intentos, reintentos pendientes y el outbox para DLQ.

- [Contrato OpenAPI](contratos/notify-svc.openapi.yaml)
- [ADR-011 · Persistencia y entrega de webhooks](adr/ADR-011-entrega-webhooks.md)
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
propia en el laboratorio. El servicio está desplegado en las VM.

Cada resultado de envío genera una línea JSON con `event_id`,
`subscription_id`, `attempt`, `duration_seconds`, `result` y
`http_status`. El proceso conserva en la base un intento interrumpido si
una caída impide emitir su resultado. Las métricas agregan por resultado y
no usan identificadores de eventos o suscripciones como etiquetas.

## Decisiones y cobertura

| Requisito | Implementación y verificación |
|---|---|
| R1 | Alta, listado y baja lógica. Solo el alta devuelve el secreto. Se valida con casos unitarios y de gateway. |
| R2 | Consumo durable de JetStream y POST con HMAC-SHA256 del timestamp, punto y cuerpo exacto. T1 verifica la firma y T4 la recuperación. |
| R3 | Clasificación de resultados, reintentos y DLQ. T2 y T3 comprueban HTTP 500 y 400. Otros casos cubren HTTP 429 y conexión. |
| R4 | Persistencia, deduplicación por evento y suscripción, y reservas recuperables. T4 y los casos de reserva verifican la recuperación. |
| R5 | Logs, métricas y sondas internas. El caso de observabilidad valida las métricas y E1 correlaciona logs e historial. |

El máximo de cinco intentos incluye el envío inicial. Los cuatro
reintentos usan esperas de 1, 2, 4 y 8 segundos. La espera de 16 segundos
requeriría un sexto envío. Una reserva interrumpida consume un intento.

El historial conserva un único estado `delivered` por evento y
suscripción. Si el receptor ya aplicó el efecto y se pierde la respuesta o
el worker cae antes de persistir el éxito, puede haber otro POST. Para
obtener un único efecto ante ese fallo distribuido, el receptor debe
deduplicar `X-Event-Id` por suscripción de forma atómica con el efecto.
T4 y E1 acreditan lo observado en sus respectivos escenarios.

## Automatización y resultados

En un runner Linux con Python 3.13, Make y Docker Compose:

```bash
make examen-deps
make examen-test
make examen-e2e
bash examen/verificar.sh
```

`make examen-deps` prepara el entorno virtual ignorado por Git y requiere
acceso a los repositorios de dependencias. Con el entorno preparado,
`make examen-test` ejecuta las pruebas del verificador y la regresión sin acceso a
red externa. E2E levanta un proyecto Compose de nombre aleatorio,
genera valores de prueba, usa puertos de loopback asignados por Docker
y elimina solamente los recursos de ese proyecto al terminar. Ante un
fallo guarda los logs y el estado de la red en `resultados/diagnosticos/`
antes de retirar el proyecto.

Si la VM requiere sudo para acceder a Docker, autenticarlo en la misma
terminal. Solo los comandos de Docker se elevan:

```bash
sudo -v
NOTIFY_DOCKER_SUDO=1 make examen-e2e
bash examen/verificar.sh
```

El verificador genera `resultados/verificacion.json` con la lista
`requisitos` para R1–R5 y el detalle de las comprobaciones de R1–R5
y T1–T4 por caso JUnit. Los informes faltantes y las pruebas
omitidas impiden aprobar la verificación. GitHub Actions publica el
artefacto `resultados-examen` con los JUnit, la verificación y los
diagnósticos disponibles. El workflow se activa por push o PR hacia
`Primer-Final-CNA`, push de la etiqueta `examen-final` y ejecución manual.

- [Captura de evidencias operativas](evidencias/README.md)
- [Preparación del despliegue Swarm](../cna/deploy/notify/README.md)

## Resultados de aceptación de `8da86dc` · 2 de diciembre de 2026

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
consola. GitHub Actions aprobó las 110 pruebas de la versión
`8da86dc`, etiquetada como `examen-final`.

## Evidencia operativa E1 · 2 de diciembre de 2026

| Medición | EX-B-E1-01 | EX-B-E1-02 |
|---|---:|---:|
| Ediciones / páginas distintas | 15 / 1 | 15 / 15 |
| Entregas exitosas con HMAC válido | 10 | 15 |
| Entregas fallidas | 5 | 0 |
| Intentos verificados | 35 | 30 |
| Interrupción (s) | 60,204 | 60,422 |
| Latencia normal promedio (ms) | 622,571 | 602,371 |
| Latencia normal mínima (ms) | 440,488 | 431,885 |
| Latencia normal máxima (ms) | 1038,158 | 806,414 |

En E1-01 las cinco entregas del corte agotaron cinco intentos cada una.
En E1-02 el receptor estaba en Docker. Las cinco entregas del corte se
recuperaron en el cuarto intento. Los 30 intentos consistieron en 15
entregas y 15 errores de conexión. Las latencias normales corresponden
a los diez controles de cada ejecución.

El informe original de E1-02 conserva `incompleto`. El colector solo
leía stdout y los logs del worker llegaban por stderr. La conciliación
posterior cruza los 30 registros recuperados con la suscripción, el
historial y las recepciones verificadas por el stub. La captura documenta
ese resultado. Desde la raíz del repositorio se reproduce sin contactar
las VM ni realizar ediciones:

```bash
python3 -B examen/evidencias/conciliar_intentos.py
```

Las instrucciones para ejecutar ambos experimentos en VM1 y sus
limitaciones se detallan en el [procedimiento E1](evidencias/README.md).

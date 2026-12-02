# ADR-011 · Persistencia y entrega de webhooks salientes

Estado: implementado y desplegado para la Variante B.

## Persistencia y ciclo de entrega

`notify-svc` consume `BOOKSTACK_PAGES` con el consumidor pull durable
`notify-svc-pages-v1`. Valida el mensaje con AsyncAPI y comprueba que su
tipo coincida con el subject. Persiste el cuerpo original y genera las
entregas de las suscripciones activas en una sola transacción. Confirma al
broker después del commit. Las claves por `event_id` y por
`(event_id, subscription_id)` hacen idempotente ese proceso.

La clave Fernet se inyecta por entorno y se conserva entre reinicios.
Cada suscripción recibe 32 bytes de aleatoriedad codificados como texto.
El worker descifra el secreto para armar la firma. La API entrega el
secreto al cliente solo durante el alta. La baja lógica mantiene el
historial, cancela entregas pendientes y evita nuevas reservas. Un envío
ya iniciado puede terminar.

Las reservas usan `FOR UPDATE SKIP LOCKED`, un vencimiento de diez segundos
y un token de propietario. Hay un índice único parcial para limitar a una
la entrega en curso de cada suscripción, incluso entre procesos. El
worker mantiene un bloqueo sobre la fila durante el POST. Los demás
workers pueden tomar entregas de otros suscriptores. Si el proceso cae,
se libera el bloqueo y puede recuperarse la reserva al vencer. El
intento previo queda registrado como `interrupted` y consume un intento.
El token impide que un worker antiguo sobrescriba el resultado de una
reserva posterior. Solo se reclaman filas pendientes o reservas vencidas.

## Reintentos y DLQ

El enunciado enumera 1, 2, 4, 8 y 16 segundos y fija cinco intentos totales.
El primero es inmediato. Se aplican esperas de 1, 2, 4 y 8 segundos para
un máximo de cinco envíos. Los 16 segundos serían el intervalo anterior
a un sexto intento y quedan fuera del límite.

El plazo de tres segundos cubre resolución DNS, conexión, escritura y
recepción de las cabeceras HTTP. La respuesta se clasifica por su código.
Se reintentan timeout, errores transitorios de conexión, HTTP 429 y
HTTP 5xx. Otros 4xx, redirecciones y destinos bloqueados quedan terminales.
Al agotar el presupuesto, el cambio a `failed` y el registro para DLQ
se guardan en la misma transacción. El publicador bloquea la entrada del
outbox hasta recibir el `PubAck` de `CNA_DLQ`. Usa el ID de entrega como
`Nats-Msg-Id` para deduplicar dentro de la ventana de JetStream. Un fallo
entre el PubAck y el commit puede causar una publicación repetida fuera
de esa ventana.

## Alternativas y compromiso elegido

- **Como máximo una vez.** Se descartó realizar un único envío y dar por
  consumida la oportunidad antes del POST. Evitaría reenvíos del emisor,
  pero una caída previa al POST o un error transitorio podría perder
  la entrega sin posibilidad de recuperación.
- **Al menos una vez.** Se descartó reintentar hasta obtener confirmación
  sin límite de intentos. Mantendría la entrega recuperable mientras el
  receptor pudiera volver a estar disponible, a costa de duplicados y
  de retener trabajo indefinidamente para destinos con fallas prolongadas.

El servicio combina reintentos acotados y DLQ con una entrega persistida
por evento y suscripción. Puede recuperarse de fallas transitorias
dentro del presupuesto y conserva registro de los fallos terminales.
El receptor asume la deduplicación del efecto cuando el resultado
de un POST es incierto.

## Límite de exactamente una vez

Si el receptor acepta el POST y el proceso cae antes de registrar
`delivered`, la recuperación puede volver a enviarlo. PostgreSQL y el
receptor HTTP carecen de una transacción compartida para cerrar esa
ventana. Una respuesta HTTP perdida tras procesar el POST plantea el
mismo problema. El servicio mantiene un único estado exitoso persistido
por par evento-suscripción. Para conseguir un único efecto, el receptor
debe deduplicar por `X-Event-Id` en el ámbito de cada suscripción y
guardar la deduplicación de forma atómica con el efecto.

## Protección del transporte

Cada intento resuelve el destino, valida las direcciones y conecta a una
IP validada conservando la autoridad HTTP y el hostname de TLS. Las
redirecciones y los proxies del entorno están deshabilitados. El modo de
destinos privados requiere configuración explícita para el laboratorio.

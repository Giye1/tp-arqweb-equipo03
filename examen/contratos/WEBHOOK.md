# Webhook saliente

El servicio envía un POST con `Content-Type: application/json`
y el sobre JSON del [contrato de eventos](../../cna/contracts/bookstack.asyncapi.yaml).

| Cabecera | Valor |
|---|---|
| `X-Event-Id` | UUID del evento de JetStream. Se mantiene en los reintentos. |
| `X-Timestamp` | Segundos Unix en decimal ASCII al firmar el intento. |
| `X-Signature` | Prefijo `sha256=` seguido de 64 dígitos hexadecimales en minúscula. |

El secreto devuelto en el alta se usa como texto UTF-8. El mensaje de
entrada del HMAC es el timestamp ASCII, un punto ASCII y el cuerpo HTTP
exacto. El receptor calcula el HMAC-SHA256 sobre el cuerpo recibido antes de
interpretarlo como JSON y compara la firma en tiempo constante. Un cambio
de espacios, orden de campos o codificación del cuerpo puede invalidar
la firma.

```text
signature = "sha256=" + hex(HMAC_SHA256(
    UTF8(secret), ASCII(timestamp) + b"." + raw_body
))
```

[Secuencia de dos fallos y un éxito](../diagramas/dos-fallos-un-exito.mmd)

## Pruebas de aceptación

- T1 valida el HMAC y rechaza una firma alterada.
- T2 verifica tres intentos para la serie 500, 500 y 200 y el estado `delivered`.
- T3 verifica un único intento para 400 y estado `failed`. Un receptor de
  10 segundos no debe retrasar a un receptor sano más de un segundo.
- T4 reinicia el servicio con un reintento pendiente y comprueba recuperación
  y ausencia de duplicados registrados como exitosos en ese escenario.
  Para la ventana entre aceptación HTTP y persistencia de `delivered`,
  véase el [límite distribuido en ADR-011](../adr/ADR-011-entrega-webhooks.md#límite-de-exactamente-una-vez).

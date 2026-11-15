# Configuraciones de observabilidad C3

Fuente canónica de Grafana, Prometheus, Loki, Jaeger y entradas privadas Nginx. Los scripts de instalación y ensayos están en [deploy/fase7/c3-observabilidad](../deploy/fase7/c3-observabilidad/README.md).

| Archivo | Función |
|---|---|
| compose.yaml | Cuatro auxiliares en VM-1, versiones fijas, límites y puertos loopback |
| prometheus.yml | Seis procesos HTTP de negocio/puente y recolector de colas |
| dashboards/cna-red.json | RED p50/p95/p99, profundidad NATS/Redis y DLQ |
| provisioning/ | Fuentes Grafana y tablero provisionados |
| loki.yaml | Logs locales, retención 24 h, almacenamiento propio |
| jaeger.yaml | OTLP HTTP y consulta Jaeger v3; memoria limitada a 1000 trazas |
| cna-observabilidad-interna.conf | Webhook local 9085 e ingesta host-only 9088 por ACL |
| alerts/ | Estado de las reglas: alerta real F7-E12 pendiente |

Desde la raíz: `python cna/deploy/fase7/empaquetar-c3.py`. Este empaquetador combina estos archivos con los scripts en un paquete autocontenido; dentro de la VM mantiene la carpeta `c3-observabilidad/` ya usada en el laboratorio. No hay dos copias editables de las configuraciones. SHA256SUMS corresponde al paquete combinado, no debe ejecutarse sobre la carpeta de scripts sin empaquetar.

**Acreditado:** F7-E9 tablero y F7-E10 logs de una edición real por request_id. **Preparado/desplegado:** SDK OpenTelemetry en S1/S2/puente y Jaeger; todavía falta la edición real con su JSON/captura F7-E11. **Pendiente:** alerta durante C1, F7-E12. No declarar C3 completo.

VM-1: contenedores auxiliares con límites totales 1408 MiB; UI Grafana 127.0.0.1:3000 y Jaeger 127.0.0.1:16686, acceso por túneles SSH. Loki 3100 y OTLP 4318 permanecen en loopback. El receptor Nginx 192.168.145.129:9088 solo admite ingesta desde VM-1/VM-2; no publica consultas ni borrado. VM-2: recolector 96 MiB, 8086 solo desde VM-1. Agentes de logs systemd con límite separado 96 MiB por nodo.

Los histogramas actuales incluyen sondas/scrapes; el del worker es HTTP, no tiempo de exportación. Archivo NATS retenido no equivale a backlog. DLQ=1 es el ensayo histórico F6-E13, no una alerta C3 nueva. Las trazas en memoria se pierden al reiniciar Jaeger: exportar el JSON del ensayo antes de cerrar. Nunca versionar contraseñas, URLs con token, cookies, datos de Loki ni volúmenes.

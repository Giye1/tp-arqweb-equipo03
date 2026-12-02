# Servicios: código, Dockerfile y pruebas

Los paquetes Python usan nombres con guion bajo; sus carpetas de imagen usan guion. Los tests de contrato/transversales se comparten en `tests/`, sin duplicar código. Cada carpeta de imagen tiene un README que enlaza sus tres componentes.

| Servicio | Implementación | Dockerfile | Pruebas |
|---|---|---|---|
| S1 | [search_svc](search_svc/) | [search-svc](search-svc/Dockerfile) | test_search.py, test_search_resilience.py |
| S2 | [audit_svc](audit_svc/) | [audit-svc](audit-svc/Dockerfile) | test_audit.py |
| S3 API/worker | [export_svc](export_svc/) | [export-svc](export-svc/Dockerfile) | test_export.py |
| S4 | [media_svc](media_svc/) | [media-svc](media-svc/Dockerfile) | test_media.py |
| Variante B | [notify_svc](notify_svc/) | [notify-svc](notify-svc/Dockerfile) | test_notify.py |
| Puente | [event_bridge](event_bridge/) | [event-bridge](event-bridge/Dockerfile) | test_bridge.py |

`audit_svc/telemetry.py` es una biblioteca compartida de trazas opt-in; `test_telemetry.py` prueba propagación, parentesco y ausencia de secretos. No es otro proceso de negocio.

Instalar los locks en un entorno virtual de desarrollo: `pip install -r notify-requirements.in -r export-requirements.lock -r media-requirements.lock`. Desde esta carpeta, `python -m unittest discover -s tests -v` ejecuta las pruebas con un comando y dependencias simuladas. Las evidencias reales de broker/DB/gateway se conservan aparte. No se deben ejecutar los ensayos de caos contra un entorno que no sea el laboratorio.

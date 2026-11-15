# export-svc

- Código del servicio: [../export_svc/](../export_svc/).
- Imagen: [Dockerfile](Dockerfile), con contexto de construcción `cna/`.
- Pruebas compartidas: [../tests/](../tests/).
- Desde `cna/services/`, con los locks instalados: `python -m unittest discover -s tests -p "test_export.py" -v`.

Consultar [el índice de servicios](../README.md) y [el despliegue](../../README.md). Las bibliotecas y tests se mantienen centralizados para no crear copias divergentes.

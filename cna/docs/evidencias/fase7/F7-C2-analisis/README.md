# C2: análisis de originales

Reproducir desde la raíz: `python cna/deploy/fase7/analizar-c2.py`.
No requiere conexión a las VM ni dependencias externas.

`resumen.json` conserva mediciones y SHA-256 de los JSON/JSONL fuente.
Los CSV separan recursos por nodo y por servicio, sumando las réplicas en cada muestra.
CPU host: media ponderada por segundos de intervalos previos completos dentro de la ventana de carga. CPU Docker: media aritmética de muestras, donde 100% equivale a un núcleo; no equivale a la CPU host normalizada sobre todos los núcleos. Memoria host usada: MemTotal - MemAvailable, diferente de la barra htop.
Las muestras de Docker se seleccionan por inicio/fin de recolección dentro de cada carga. Son observaciones discretas; no garantizan capturar todos los picos instantáneos.

Las capturas htop con sufijo export3 marcan 03:47:39/03:48:02 UTC, dentro de la cohorte de **un worker** (03:47:26–03:48:19). Se preservan sus nombres y contenido originales; los pies del informe corrigen la interpretación.

La carga de búsqueda nativa dio 1000/1000 HTTP 200 por escenario. S1 dio 67 y 32 HTTP 200; sus RPS totales y percentiles incluyen rechazos 429/503. No sustentan una mejora de rendimiento exitoso. Exportación: las tasas por minuto son normalizaciones de ráfagas, no tasas sostenidas. El generador comparte VM-2 con los servicios. Resultados y límites se documentan en fase7-c2.tex.

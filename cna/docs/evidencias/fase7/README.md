# Evidencias Fase 7

Cada experimento de C1 requiere hipótesis, procedimiento, resultado
esperado, obtenido y recuperación medida. Mostrar prompt con usuario y
hostname y marcas de tiempo. Guardar también el registro de texto.

F7-E1/X1/P49: PASS recibido, MTTR HTTP 15,713 s; nuevo contenedor
healthy y readyz 200 a los 18,885 s; login nativo 200 en 26 muestras.
Archivos recibidos: `F7-E1-x1-caida-search.txt`,
`F7-E1-x1-caida-search.png` y extracto TXT.

X2/P50/CA-6: PASS final recibido, 20 páginas editadas durante la pausa
de S2, 20 eventos recuperados; pendientes 0 y sin ACK 0, piso ACK 48.
Recuperación confirmada 17,816 s; grupo X2-edb040c44d20.
Extracto: `F7-E2-x2-auditoria-extracto.txt`. Guardar el registro completo
como `F7-E2-x2-auditoria.txt` y la captura `F7-E2-x2-auditoria.png`.
Las incidencias PRE-F7-X2 corresponden a intentos previos de preparación,
no al resultado final satisfactorio.
Los scripts son preparación, no evidencia de ejecución exitosa.

X3/P51: PASS recibido 15/11/2026 01:15:32 UTC; job
946638b7-825e-4c77-9fd3-790d2a2f84d9 recuperado en 123,789 s,
dos intentos, otro contenedor 042a00d6f15b, ACK y PDF de 720819 bytes.
Una réplica restaurada. Extracto archivado; copiar de VM-1 el TXT completo
F7-E3-x3-export-worker.txt y guardar captura F7-E3-x3-export-worker.png.
Actualización: el TXT completo ya fue recibido y revisado; queda la captura.

X4/P52/CA-5: diez healthy tras nuevo arranque de VM-2; monolito 200 en
70 muestras. Medición hasta diez healthy: 174,870 s desde marca previa al
encendido (incluye demora humana), 215,388 s desde detectar Down.
Se conserva el 503 transitorio de S2 en la última muestra; la comprobación
posterior confirmó cinco readyz 200 sin reiniciar servicios, pero no lleva
timestamp. Extractos archivados; TXT completo y capturas por copiar.
Actualización: F7-E4-x4-caida-vm2.txt completo recibido y revisado;
las capturas siguen pendientes de archivo local.

X5/P53: PASS recibido 15/11/2026 02:10:25 UTC; netem 2 s,
timeout/backoff/circuito y límite verificados, recuperación 11,526 s
tras retirar el retardo; 26 muestras healthz/login 200, máximo admitido 2,
hilos 4/12/4, sin reiniciar S1 durante el ensayo. Perfil original
restaurado desde VM-1, readyz 200 a las 02:15:15 UTC.
Extractos archivados; copiar F7-E5-x5-latencia.txt de VM-2 y
PRE-F7-X5-perfil.txt de VM-1. Guardar captura F7-E5-x5-latencia.png
y otra de la restauración del perfil. Los resultados son de ocho consultas
concurrentes y no sustituyen C2 ni la alerta de C3.

## Capturas de lectura de los registros

Los cinco TXT completos y el perfil X5 ya están en esta carpeta.
X1 tiene captura original incorporada. Para las restantes se prepararon
vistas en `lectura-capturas/X1.txt` a `X5.txt`, extraídas por
`preparar-lectura-capturas-c1.py` sin alterar los originales ni ejecutar
fallos. Se identifican expresamente como lectura de registros archivados.
X4 conserva el 503 y distingue la comprobación posterior sin timestamp;
X5 incluye las protecciones y la restauración posterior desde VM-1.

Mostrar cada vista con Get-Content en PowerShell y capturar la ventana.
Guardar los PNG en esta carpeta con los nombres esperados por LaTeX:
F7-E2-x2-auditoria.png, F7-E3-x3-export-worker.png,
F7-E4-x4-caida-vm2.png, F7-E5-x5-latencia.png.
Si la vista no cabe legible en una ventana, conservar dos capturas y
avisar para incluir ambas; no recortar información esencial ni disminuir
el texto hasta volverlo ilegible. No volver a ejecutar los ensayos.

Actualización de archivo: recibidas y revisadas las capturas X2--X5,
encontradas inicialmente en fase6/preparacion y trasladadas a fase7 sin
alterar las imágenes. Las cinco capturas y los cinco TXT completos están
archivados. X2--X5 se presentan como lectura de los registros guardados;
las páginas horizontales del informe permiten ampliar su texto.
La última línea de X5 está parcialmente recortada en la imagen recibida.
Se conserva sin alterarla y se complementa en el informe con la confirmación
de cierre y readyz 200 extraída del TXT completo, con su marca temporal.

## C2 cerrado: originales y análisis

F7-E6: cuatro escenarios de 1000 solicitudes, c10/c50. F7-E7: 50/50 done con 1 y 3 workers (52,856/32,215 s); una réplica restaurada. F7-E8: 2164/668 muestras de recursos de VM-1/VM-2 sin errores. Seis capturas incluidas en fase7-c2.tex. Las capturas con sufijo export3 son realmente de un worker según reloj UTC y se rotulan correctamente sin alterar originales.

Análisis: `python cna/deploy/fase7/analizar-c2.py`, desde la raíz. Produce `cna/docs/evidencias/fase7/F7-C2-analisis/resumen.json` y CSV por nodo/contenedor; SHA-256 de fuentes incluido. CPU host ponderada por intervalo previo completo dentro de la carga; memoria puntual MemTotal-MemAvailable; Docker stats por intervalo completo dentro de la carga, réplicas sumadas por servicio. CPU Docker usa un núcleo como 100%; CPU host usa el total de CPU como 100%. No comparar directamente ambas escalas.

No se afirma que S1 sea más rápido: 67/32 HTTP 200 frente a 933/968 rechazos; percentiles incluyen rechazos. Fase 4 midió /login, por lo que es referencia histórica no equivalente. C3-C5 pendientes.

## C3 consolidado hasta SDK desplegado

F7-E9: tres capturas Grafana y siete targets up. F7-E10: TXT completo, extracto, dos capturas Explore y captura complementaria de edición; mismo request_id 11f451975baf022b0fc666c2c78dd66e. PRE-F7-C3-trazas-construccion.txt contiene las pruebas aisladas de imágenes y PRE-F7-C3-trazas-despliegue.txt el PASS de actualización con readyz/login 200. Estas salidas PRE no son la edición trazada F7-E11 ni una alerta F7-E12. Informe actual: cna/INFORME.pdf; fuente cna/docs/informe.

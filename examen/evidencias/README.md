# Evidencias

`make examen-test` y `make examen-e2e` generan JUnit en `resultados/`.
`bash examen/verificar.sh` cruza los casos obligatorios con los informes y
registra el SHA-256 de cada XML. La integración operativa en BookStack se
ejecuta por separado y sus resultados locales quedan en `salidas/`.

## EX-B-E1-01 · Agotamiento de reintentos

La ejecución sobre una página registró 10 entregas con HMAC válido, cinco
entregas fallidas de cinco intentos cada una y 35 intentos en total.
La interrupción observada fue de 60,204 s. La latencia normal promedio fue
622,571 ms, con mínimo de 440,488 ms y máximo de 1038,158 ms.
[Captura original](EX-B-E1-01/EX-B-E1-01-resumen.png)

Ejecutar en un host alcanzable desde notify-svc, con BookStack y el stack
ya operativos. Usar una página dedicada y sin editores concurrentes.
La cuenta de integración necesita permiso de lectura y edición en esa
página. Proporcionar el token con formato `id:secreto` y la clave de
auditoría desde archivos privados locales. Usar TLS verificado. El receptor
es un proceso de prueba temporal. El webhook privado debe estar habilitado
en notify-svc si el receptor usa una IP privada.

```bash
python3 -B examen/evidencias/operacion.py \
  --bookstack https://bookstack.local --gateway https://api.bookstack.local \
  --pagina "$PAGINA_EXAMEN" --bookstack-token-file "$TOKEN_FILE" \
  --audit-key-file "$AUDIT_KEY_FILE" --ca "$CA_PUBLICA" \
  --bind "$IP_RECEPTOR" --port 18090 --receptor-url "http://$IP_RECEPTOR:18090/webhook" \
  --notify-log-command 'sudo docker service logs --raw --since 10m cna_notify' \
  --confirmar-ediciones
```

El guion agrega marcadores a la página, enlaza cada edición con su evento
de auditoría y captura 10 recepciones con HMAC válido antes de detener el
receptor. Luego realiza cinco ediciones y vuelve a iniciar el receptor a
los 60 segundos. Guarda el intervalo observado, las latencias, el
historial terminal y los logs por intento. Los marcadores quedan en la
página de pruebas. La suscripción se desactiva al terminar.

Cinco envíos con esperas 1 + 2 + 4 + 8 acumulan 15 segundos de backoff.
Incluso si los cinco intentos consumen el plazo HTTP completo, el
presupuesto teórico sin esperas de planificación es de unos 30 segundos.
Por eso los eventos que empiezan suficientemente temprano durante el
corte pueden terminar `failed` antes de que vuelva el receptor. La
restauración se comprueba con su sonda HTTP. El guion conserva los estados
observados y distingue la restauración del receptor de una entrega
posterior exitosa. No reprograma fallos terminales ni agrega una edición
fuera de las 15 solicitadas. Los informes parciales se mantienen como
`incompleto`.

## EX-B-E1-02 · Recuperación con Docker

La ejecución sobre 15 páginas distintas registró 15 entregas con HMAC
válido. Las cinco del corte se recuperaron en el cuarto intento. La
interrupción fue de 60,422 s. La latencia de los diez controles promedió
602,371 ms, con mínimo de 431,885 ms y máximo de 806,414 ms.
[Captura de la conciliación](EX-B-E1-02/EX-B-E1-02-resumen.png)

El informe automático quedó `incompleto` porque el colector descartaba
stderr, donde `logging.StreamHandler()` escribe los eventos
`webhook_attempt`. `docker service logs --raw` conserva el canal de
origen. El colector ahora fusiona los dos canales y conserva solo los
campos de intentos del experimento. La política de envío sigue siendo la
del servicio desplegado.

### Reproducir la conciliación sin ediciones

Desde la raíz del repositorio:

```bash
python3 -B examen/evidencias/conciliar_intentos.py
```

El guion lee `operacion.json`, `recepciones.jsonl` e `intentos.jsonl` de
E1-02 y escribe el resultado a stdout. Verifica 30 intentos para la misma
suscripción, 15 exitosos y 15 errores de conexión. Cruza los
`event_id`, IDs de página, estados, numeración de intentos y tiempos del
corte. La validación HMAC procede de la observación del stub durante la
entrega. La conciliación usa esa observación registrada y carece del
secreto y los cuerpos para recalcular las firmas. El original, incluida
su marca `incompleto`, se conserva.

Las tres pruebas offline del colector y de la conciliación se ejecutan
con `python3 -B -m unittest discover -s examen/evidencias -p test_conciliacion.py -v`.

### Procedimiento para una ejecución nueva

Desde VM1, ejecutar el siguiente comando tras revisar el guion. La cuenta
de BookStack debe poder crear y editar páginas en el libro 2. El puerto
18090 de la IP indicada debe estar libre y ser alcanzable desde notify-svc.
El comando usa el certificado y los archivos privados existentes.

```bash
cd /home/arqweb/tp-arqweb-equipo03 &&
sudo -v &&
python3 -B examen/evidencias/operacion_docker.py \
  --bookstack https://bookstack.local --gateway https://api.bookstack.local \
  --bookstack-token-file "$HOME/.examen-notify/bookstack-token" \
  --audit-key-file "$HOME/.examen-notify/audit-key" \
  --ca /etc/ssl/certs/bookstack.crt --receptor-ip 192.168.95.128 \
  --confirmar-ediciones
```

El guion comprueba la imagen local, el acceso a los logs y las APIs.
Abre una suscripción temporal y arranca el stub con red host y el archivo
montado en solo lectura. Usa `--pull=never` y pasa el secreto HMAC por
stdin en cada arranque. Crea 15 páginas distintas, edita una vez cada una
y verifica las primeras 10 entregas con auditoría, historial y el HMAC
comprobado por el receptor.

El guion mide 60 segundos con reloj monotónico desde la confirmación de
la parada hasta solicitar el reinicio del mismo contenedor. Lanza los
cinco PUT restantes en paralelo en el segundo 54. El intervalo medido
hasta que responde `/health` incluye el arranque y el sondeo. Los tiempos
de BookStack, la propagación del evento y la planificación de notify-svc
pueden afectar cuántos reintentos se observan. El objetivo es observar
diez controles válidos y cinco recuperaciones con reintento. La prueba
registra tanto las entregas exitosas como las fallidas y las que lleguen
al receptor por primera vez después del reinicio. Para contar una
recuperación exige un PUT confirmado durante el corte, un intento fallido
registrado antes del reinicio y una entrega posterior con HMAC válido.
La clasificación temporal de los logs presupone relojes sincronizados
entre VM1 y el nodo que ejecuta notify-svc.

Cada ejecución crea `salidas/EX-B-E1-02-<id>/` con `operacion.json` y,
si arrancó el receptor, `recepciones.jsonl`. El informe conserva el
`event_id`, el ID de página, el estado final, los intentos reconciliados
con los logs y la latencia desde el inicio del PUT hasta la recepción.
`capturado` indica que se completó la captura de los estados terminales
y se conciliaron los intentos. El contador
`recuperadas_con_reintento` indica cuántas de las cinco recuperaciones
quedaron demostradas. Un error de captura genera evidencia parcial.
Al terminar se desactiva la suscripción y se elimina el contenedor.
Las páginas quedan en el libro para inspección. Un apagado abrupto o
`SIGKILL` puede impedir la limpieza; el informe, cuando se puede
escribir, registra su resultado. Revisar la evidencia local antes de
incorporarla al repositorio.

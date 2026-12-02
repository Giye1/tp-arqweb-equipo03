# Evidencias

`make examen-test` y `make examen-e2e` generan JUnit en `resultados/`.
`bash examen/verificar.sh` cruza los casos obligatorios con los informes y
registra el SHA-256 de cada XML. La integración operativa en BookStack se
ejecuta por separado y sus resultados locales quedan en `salidas/`.

## Ediciones reales y caída del receptor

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

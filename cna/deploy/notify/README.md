# Preparación Swarm de notify-svc

Esta variante se prepara desde el clúster CNA recuperado, con un manager
activo en VM1, un worker Ready en VM2 y los diez servicios existentes
operativos. El renderizador histórico conserva sus diez servicios si se
invoca sin argumentos. La variante de examen agrega `cna_notify`, reutiliza
la red y los volúmenes externos, y usa las IP del laboratorio actual en
los accesos a BookStack y OTLP.

1. Construir y etiquetar la imagen en el worker, o publicarla en un registro
   accesible por el worker. Seleccionar una etiqueta inmutable o un digest.

   ```bash
   docker build -f cna/services/notify-svc/Dockerfile -t cna-notify-svc:examen-v1 cna
   ```
2. Provisionar los secretos externos `cna_notify_db_password` y
   `cna_notify_encryption_key` por stdin desde un gestor o archivo privado.
   La clave debe ser Fernet y mantenerse para descifrar las suscripciones
   existentes. Se reutilizan `cna_pg_admin_password` y `cna_nats_token`.
3. Provisionar `notify_db` y `notify_owner` sobre el PostgreSQL existente.
   En el manager, crear la config y lanzar la tarea administrativa de una
   sola ejecución. Usar la misma imagen que se indique en el renderizado.

   ```bash
   notify_image='cna-notify-svc:examen-v1'
   notify_config=$(docker config create -q "cna-notify-pg-$(date +%s)" cna/deploy/notify/inicializar-postgres.py)
   docker service create --name cna_notify_pg_init --mode replicated-job --replicas 1 \
     --constraint 'node.hostname==cna-node1' --network cna_backend \
     --secret source=cna_pg_admin_password,target=pg_admin_password,uid=10001,gid=10001,mode=0400 \
     --secret source=cna_notify_db_password,target=notify_db_password,uid=10001,gid=10001,mode=0400 \
     --config "source=$notify_config,target=/init-notify.py" --entrypoint python \
     "$notify_image" -B /init-notify.py
   docker service ps cna_notify_pg_init
   docker service logs --raw cna_notify_pg_init
   ```

   Esperar que la tarea termine en `Complete`. Puede volver a ejecutarse
   con otro nombre de tarea si se requiere validar el aprovisionamiento.
   La aplicación crea el esquema después de autenticarse como `notify_owner`.

4. Preparar el filtro del puerto publicado en VM2. TCP 8087 debe aceptar
   conexiones de VM1 (`192.168.95.128`) para el gateway y Prometheus.
   Aplicar el patrón de `DOCKER-USER` usado en
   [preparar-worker.sh](../stack-completo/preparar-worker.sh), adaptado a
   la subred actual, antes de publicar el puerto. Revisar el presupuesto
   de recursos y conexiones del clúster.
5. Generar el manifiesto y los archivos de red para examen. El modo privado
   es necesario si se usa un receptor de laboratorio de IP privada.

   ```bash
   mkdir -p resultados/deploy
   python3 cna/deploy/stack-completo/render-stack.py \
     --notify-image "$notify_image" --allow-private-targets > resultados/deploy/stack.json
   python3 cna/deploy/notify/render-red.py resultados/deploy
   ```

   El manifiesto referencia los valores de `POSTGRES_INIT_CONFIG`,
   `NATS_CONFIG_CONFIG`, `NATS_START_CONFIG` y `REDIS_START_CONFIG`
   existentes. Exportar sus nombres desde el inventario del stack CNA,
   validar con `docker stack config` y mantener las referencias external.
   Cuando se autorice el despliegue, aplicar el manifiesto al stack `cna`,
   confirmar `cna_notify` healthy y después instalar en VM1 los archivos
   Nginx y Prometheus generados, respaldando la configuración existente.
   Las dos configuraciones Nginx deben corresponder a la misma subred
   para que la prueba de sintaxis y el `bind` interno funcionen.

Las rutas de suscripción e historial pasan por Nginx. `/metrics` se
consulta mediante el puerto privado y Prometheus. El procedimiento
histórico F6-E16 conserva su propio flujo de diez servicios.

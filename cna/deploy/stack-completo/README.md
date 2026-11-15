# Despliegue completo CNA desde fuente Git

**Estado actual:** F6-E16 original verificada. El manifiesto incorpora los pines 1.1.0 de S1/S2/puente y su endpoint OTLP tras la actualización incremental C3; esa actualización no se presenta como una nueva ejecución F6-E16. Procedimiento y prerrequisitos actuales: [cna/README.md](../../README.md).


El equipo pidió posponer el commit hasta terminar la implementación de
Fase 6. `preparar-paquete.py` permite probar previamente los cambios
locales sin crear commits: etiqueta el paquete como `preparacion` y no
declara aprobado el requisito de fuente Git limpia. Después del commit
con la identidad de Guillermo se exportará y repetirá con `empaquetar.ps1`.

`render-stack.py` declara los diez servicios, imágenes exactas, recursos,
puertos privados, red y volúmenes existentes. Produce JSON, formato válido
para `docker stack deploy -c`. No se usa `:latest`.

El laboratorio debe tener B1 y B2 operativos: dos nodos, imágenes locales
preparadas en VM-2, cuatro volúmenes con sus propietarios, bases y buckets
inicializados, secretos Swarm y certificado CA externo. Es un despliegue
completo sobre esa infraestructura preparada, no una instalación de VMware,
un reinicio desde discos vacíos ni una restauración de backups.

1. Guardar las fuentes en Git; desde PowerShell ejecutar `empaquetar.ps1`.
   Se exporta únicamente el árbol de `cna/deploy` del commit, sin cambios
   locales. El paquete incluye su commit y hashes SHA-256.
2. Extraer el paquete en directorios nuevos de ambas VM. En VM-2 ejecutar
   `sudo bash cna/deploy/stack-completo/preparar-worker.sh` desde la raíz
   extraída. Comprueba imágenes/volúmenes y prepara el filtrado privado
   del puerto de auditoría 8082. No cambia los almacenes.
3. En VM-1, desde la raíz extraída, ejecutar **un comando**:

   ```bash
   sudo bash cna/deploy/stack-completo/desplegar-manager.sh
   ```

El comando valida la integridad de la exportación y las referencias a
secretos. Genera configs inmutables por hash, verifica el estado previo,
ejecuta un `docker stack deploy` para los diez servicios y espera sus
healthchecks reales. Conserva volúmenes, credenciales e imágenes probadas.
Actualiza Nginx con respaldo y comprueba TLS, login nativo y las cuatro
rutas protegidas. El gateway incluye auditoría en `/v2/audit`, cuyo
upstream 8082 acepta únicamente conexiones de VM-1.

El observador temporal utiliza la imagen existente de auditoría y ejecuta
solo GET contra la API local de Docker para inspeccionar salud y límites.
Requiere UID 0 para acceder al socket; no es un microservicio, no imprime
variables/secretos y se elimina al terminar. Su límite adicional es 128
MiB: 1920 + 96 (recolector C3, si está activo) + 128 = 2144 MiB durante la revisión, por debajo de los 2599,37
MiB visibles del nodo. Los servicios de aplicación conservan UID 10001.

Guardar la salida completa y la captura de los diez contenedores healthy
como F6-E16. Una salida fallida no acredita el criterio. El manifiesto
puede recrear procesos; no borrar el stack ni los volúmenes para probarlo.
El usuario de API, los Webhooks y el certificado de BookStack permanecen
como configuración de integración existente, sin cambiar su código.
La comprobación final incluye una consulta autenticada de auditoría por
gateway para localizar el evento real de edición ya documentado en F6-E4.
La credencial se monta como secreto solo en esa tarea temporal y no se imprime.

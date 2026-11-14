# Revisión común B2

No repetir F6-E4--E8. Esta revisión comprueba los requisitos comunes de
5.2 en los cinco procesos de los cuatro servicios, y que S3/S4 conservan
los datos de sus pruebas originales después de recrear sus contenedores.
La recreación/persistencia de S2 ya está registrada; S1 ya se reemplazó
durante la corrección de F6-E4. No se equipara esta revisión con los
experimentos X1--X5 de Fase 7.

1. VM-1: `sudo bash ~/b2-cierre/recrear-manager.sh`.
2. VM-2: `sudo python3 ~/b2-cierre/verificar-worker.py`.

Se consultan /healthz, /readyz, /metrics, X-Request-ID y el log JSON real
con ese identificador. Se verifican las cinco claves requeridas del log,
el contador por código y el histograma. Se imprimen solo los nombres de
variables *_FILE, nunca credenciales. El script enumera tests en cada
imagen y conserva como referencia el comando único de ejecución.
S4 ejecuta además sus 15 pruebas en un contenedor aislado sin red/datos,
porque su salida Linux completa no se había recibido en el registro.
No se repiten los tests de las otras imágenes ya verificados en Linux.

Datos leídos, sin publicar eventos ni modificar contenido:
- S1: página 3 por búsqueda beta.
- S2: evento original F6-E5 38213507-ee9d-4c9b-8ed8-e901cd1b62e6.
- S3: job F6-E6 1b369be4-da20-4155-b958-a48809b97b3e en done y mismo
  archivo de 701828 bytes en MinIO con metadato de correlación.
- S4: media F6-E8 823c50fe-9c9e-5ecd-996c-7f1a4f92ff22, original de
  1946 bytes y miniatura 320x240.

Guardar salidas/capturas de ambas VM como B2-recreacion y B2-revision-comun.
La comprobación del script solo es prueba cuando se recibe su salida real.
B3, B4 y B5 conservan evidencias propias y no se declaran completos por B2.

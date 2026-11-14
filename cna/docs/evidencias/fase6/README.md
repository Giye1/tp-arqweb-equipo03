# Evidencias de Fase 6

Estado actual: B1 documentado. B2 funcional y revisión común verificados: S1 con F6-E4/CA-3 y borrado; S2 con F6-E5 y persistencia; S3 con F6-E6/F6-E7; S4 con F6-E8. El extracto final de la revisión común está guardado; falta copiar las salidas completas B2-recreacion.txt y B2-revision-comun.txt desde las VM. B3–B5 no se declaran completos. El [resumen vigente](../../fase6-seguimiento.md) identifica los pendientes frente a los registros históricos.

Preparación de VM-2: [`PRE-B1-VM2-primer-arranque-aislado.png`](preparacion/PRE-B1-VM2-primer-arranque-aislado.png) muestra el primer arranque aportado por el integrante: hostname `arqwebserver`, `machine-id` heredado y ambas interfaces sin enlace (`DOWN` / `NO-CARRIER`). Las MAC mostradas ya difieren de VM-1. Quedan pendientes cambiar el hostname y separar los identificadores del invitado. La captura de consola no demuestra por sí sola la asignación de RAM ni sustituye la captura de configuración de VMware.

| Prueba | Evidencia | Archivo sugerido | Estado |
|---|---|---|---|
| P33 | F6-E1 | `preparacion/F6-E1-nodos-swarm.png` y `preparacion/PRE-B2-VM2-nodos-swarm.txt` | Captura revisada: dos nodos Ready, manager Drain y worker Active |
| P34 | F6-E2 | `preparacion/PRE-B1-VM1-ufw-Swarm.png`, `preparacion/F6-E2-ufw-vm2.png`, `preparacion/PRE-B2-VM2-ufw-vm2.txt` | UFW de ambos nodos revisado; filtrado de futuros puertos Docker se comprobará al desplegarlos |
| P35 | F6-E3 | `preparacion/F6-E3-certificado-doble-san.png` y `preparacion/PRE-B1-hosts-dos-dominios.png` | Doble SAN, TLS 1.3 verificado y login HTTP 200; captura revisada |
| P36 | F6-E4 | `preparacion/F6-E4-busqueda-edicion-real.png` y `.txt`; salida previa en `preparacion/PRE-B2-VM2-S1-gateway-antes.txt` | Verificado: alfa → beta por evento real y gateway; cota conservadora 4,0 s, sin reconciliación REST durante el ensayo (CA-3) |
| P37 | F6-E5 | `preparacion/PRE-B2-VM2-evento-duplicado.png` y `.txt`; `PRE-B2-VM2-persistencia.png` y `.txt` | PASS: dos entregas, un registro; mismo evento conservado tras reemplazo; sondas, filtros, métricas y correlación verificados. Webhooks reales B4 pendientes |
| P38 | F6-E6 | `preparacion/F6-E6-exportacion-curl.txt`; captura sugerida `F6-E6-exportacion-curl.png` | PASS: POST 202, queued/running/done, PDF real de 701828 bytes, URL HTTP 200 y luego 403 al vencer; job 1b369be4-da20-4155-b958-a48809b97b3e |
| P39 | F6-E7 | `preparacion/F6-E7-objeto-minio.png` y `.txt` | Captura verificada: bucket exports PRIVATE, mismo PDF del job F6-E6, 685,4 KiB (701828 bytes) |
| P40 | F6-E8 | `preparacion/F6-E8-medios-gateway.txt`; captura esperada `F6-E8-medios-gateway.png` | PASS: PNG 640x480, original identico, miniatura 320x240 por gateway, idempotencia y media.uploaded real confirmado |
| P41 | F6-E9 | `preparacion/F6-E9-imagenes.png` y `F6-E9-E10-contenedores.txt` | Verificado: etiquetas explícitas y tamaños; tabla incorporada al LaTeX B3 |
| P42 | F6-E10 | `preparacion/f6-E10-inspeccion-contenedores.png` y registro completo filtrado | PASS: perfiles de aplicación; diez contenedores healthy; límites agregados 1920 MiB frente a 2599,37 MiB visibles |
| P43 | F6-E11 | `preparacion/F6-E11-webhooks.png` y `F6-E11-endpoint-oculto.png` | Capturas revisadas: activo, tres eventos de páginas, endpoint cubierto sin exponer token |
| P44 | F6-E12 | `preparacion/F6-E12-evento-broker..png` y `F6-E12-evento-broker.txt` | Verificado mediante CLI NATS v0.2.4: mismo UUID de la edición F6-E4 y mensaje CNA_DLQ/1 coincidente con F6-E13 |
| P45 | F6-E13 | `preparacion/F6-E13-dlq.png` y `F6-E13-dlq.txt` | PASS: ValidationError por falta de version, cinco entregas, PubAck original PLATFORM_EVENTS/4 y llegada a CNA_DLQ/1; event_id y request_id conservados |
| P46 | F6-E14 | Script `evidencia-rate-limit-vm1.py`; registro `F6-E14-E15-gateway.txt` en VM-1 por copiar | nginx -t satisfactorio según PASS recibido; configuración completa impresa por el script y conservada en el repositorio |
| P47 | F6-E15 | `preparacion/F6-E15-rate-limit-429.png..png` y extracto TXT | PASS: 75 respuestas 429 JSON y 25 respuestas 401, 100 solicitudes concurrentes; correlación verificada |
| P48 | F6-E16 | `preparacion/F6-E16-despliegue-final-extracto.txt`; registro completo y captura final por copiar desde VM-1 | PASS final 05:58:47 UTC: exportación Git 65b1173, diez contenedores healthy, cuatro rutas, login 200 y evento real recuperado en auditoría por gateway |

En terminal, capturar usuario/hostname, comando y resultado real. Acompañar capturas extensas con texto/JSON. No guardar claves privadas, secretos, cookies, tokens de API ni el token de unión a Swarm. `docker inspect` completo puede contener variables sensibles: guardar solo los campos necesarios.

El informe LaTeX incorpora B1 en `fase6-b1.tex`, con las capturas revisadas y las limitaciones observadas. No se confunde el cierre de infraestructura con la verificación del despliegue completo. Los ítems B2–B5 se incorporarán al completarse.

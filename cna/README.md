# BookStack Cloud Native · TP Integrador II · Equipo 03

**[INFORME PDF PARA EL PROFESOR](INFORME.pdf)** · [Fuentes LaTeX y compilación](docs/informe/README.md) · [Matriz P26–P62](docs/matriz-pruebas.csv) · [Seguimiento Fase 7](docs/fase7-seguimiento.md)

Repositorio oficial: [SofiaMereles/tp-arqweb-equipo03](https://github.com/SofiaMereles/tp-arqweb-equipo03). Rama: **tp2-cloud-native**. Integrantes: Sofia Mereles, Alba Martinez y Guillermo Gonzalez.

## Estado de este avance

Fase 5 A1–A5 y Fase 6 B1–B5 documentadas y verificadas. C1 (cinco ensayos) y C2 (carga/escalado) documentados con sus límites. C3 tiene **F7-E9 tablero y F7-E10 correlación real verificadas**; SDK/Jaeger ya desplegados, pero **faltan la edición trazada F7-E11 y la alerta F7-E12**. C4 (Trivy/SBOM/rotación) y C5 (cierre, demo y defensa) pendientes. No se declara entrega final; **v2.0.0 se creará al cerrarla**.

Los RPS de S1 en C2 incluyen muchos rechazos 429/503: no se presentan como una mejora de búsquedas exitosas. En X4 se conserva la salvedad de readiness transitoria y comprobación posterior. El detalle está en el informe y las evidencias originales.

## Estructura de los entregables

```text
cna/
├── INFORME.pdf
├── README.md
├── services/                  # Código, Dockerfiles y pruebas compartidas
│   ├── search-svc/, audit-svc/, export-svc/, media-svc/, event-bridge/
│   ├── search_svc/, audit_svc/, export_svc/, media_svc/, event_bridge/
│   └── tests/
├── contracts/                 # OpenAPI 3.1 y AsyncAPI 3.0
├── deploy/                    # Preparación, stacks y ensayos
│   ├── stack-completo/        # Despliegue CNA en un comando
│   └── fase7/                 # C1, C2 y scripts C3
├── observability/             # Fuente canónica de configuraciones
│   ├── dashboards/, provisioning/, alerts/
│   └── compose.yaml, prometheus.yml, loki.yaml, jaeger.yaml
└── docs/
    ├── informe/               # main.tex, capítulos y compilador
    ├── adr/                   # ADR-006 a ADR-010
    ├── diagramas/a4/          # C4 y secuencias con caminos de error
    ├── a5/                    # Plan de migración, reversión y riesgos
    ├── evidencias/fase5/, fase6/, fase7/
    └── matriz-pruebas.csv
```

Los nombres con guion son carpetas de imagen; los nombres con guion bajo son paquetes Python. [El índice de servicios](services/README.md) enlaza código, Dockerfile y pruebas por servicio, sin duplicar bibliotecas ni tests. Las configuraciones C3 se editan únicamente en `observability/`; el empaquetador las incorpora junto con los scripts al paquete para las VM.

## Entorno reproducido y requisitos previos

| Nodo | Función | IP host-only | Recursos asignados |
|---|---|---|---|
| VM-1 arqwebserver | BookStack LNMP nativo, Nginx gateway, manager Swarm Drain; observabilidad auxiliar Compose | 192.168.145.129 | 2 vCPU, 4 GiB RAM |
| VM-2 cna-node1 | Worker Swarm, servicios y almacenes CNA | 192.168.145.130 | 2 vCPU, 3 GiB RAM |

Usuario Linux del laboratorio: `arqweb`; contraseñas no versionadas. Ubuntu Server 26.04.1, Docker Engine 29.9.3 y plugin Compose 5.7.1 según relevamiento. La RAM visible es menor que la asignada: aprox. 3,27/2,54 GiB. Las IP de `ens33` pueden cambiar con la red; la integración usa `ens37` host-only. La adaptación respecto a la IP de VM-1 del enunciado se documenta en B1; no copiar una IP antigua sin comprobarla.

Windows debe resolver **bookstack.local y api.bookstack.local a 192.168.145.129** en su archivo hosts. El certificado de VM-1 incluye ambos SAN y se conserva en `/etc/ssl/certs/bookstack.crt`; su clave privada no está en Git. El navegador puede requerir confianza explícita en la CA local; los scripts de evidencia verifican CA y nombre con TLS 1.3.

El despliegue en un comando de B5 parte de infraestructura preparada: dos nodos Ready, imágenes exactas en VM-2, red `cna_backend`, secretos Swarm, CA como Docker config, bases/buckets inicializados y cuatro volúmenes externos. **No instala VMware/Ubuntu ni restaura una base vacía.** No borrar stacks/volúmenes para reproducir un resultado.

## Preparación inicial (solo en un laboratorio nuevo)

1. Partir de la VM base TP I con BookStack/Nginx/PHP/MariaDB operativos. Crear backup y verificar restauración aislada según [B1 en el informe](docs/informe/fase6-b1.tex) y `deploy/scripts/backup-vm1.sh`. El backup contiene datos/secretos y no se versiona.
2. Crear VM-2 como clon enlazado, asignar hostname/machine-id/claves SSH/IP/MAC propios y registrar sus recursos. Instalar Docker con `deploy/scripts/instalar-docker-ubuntu.sh`. Confirmar que ambos nodos se comuniquen por host-only.
3. Formar Swarm con VM-1 manager y VM-2 worker; dejar VM-1 en Drain para aplicaciones. El token de unión se obtiene localmente con Docker y no se publica. Configurar UFW y el filtro DOCKER-USER de los runbooks: puertos de servicio en VM-2 solo desde VM-1; no abrirlos a Windows/exterior.
4. Preparar S2, S1, S3, S4 y puente con los runbooks siguientes. Generan secretos y migraciones separadas sin acceder a MariaDB desde los microservicios. BookStack necesita una cuenta API de solo lectura y otra con Export content para exportación; los scripts reciben tokens con entrada oculta. Registrar los tres Webhooks de páginas sin publicar su token.

| Componente | Runbook y empaquetado desde la raíz del checkout |
|---|---|
| S2 + PostgreSQL + NATS | [b2-audit](deploy/b2-audit/README.md), `python cna/deploy/scripts/empaquetar-b2.py audit` |
| S1 | [b2-search](deploy/b2-search/README.md), `python cna/deploy/scripts/empaquetar-b2.py search` |
| S3 + Redis/MinIO | [b2-export](deploy/b2-export/README.md), `python cna/deploy/scripts/empaquetar-b2.py export` |
| S4 | [b2-media](deploy/b2-media/README.md), `python cna/deploy/scripts/empaquetar-b2.py media` |
| Webhooks/puente | [b4-integration](deploy/b4-integration/README.md), `python cna/deploy/scripts/empaquetar-b2.py bridge` |
| Gateway TLS | [b5-gateway](deploy/b5-gateway/), `instalar-gateway-vm1.sh` |

Los encabezados históricos de esos runbooks describen su etapa inicial; el estado actual lo fijan este README, el informe y la matriz. Cada paquete identifica commit base y hash de fuentes; construir en VM-2 y desplegar desde VM-1. **Si se reconstruyen fuentes con nuevas etiquetas, actualizar las referencias del manifiesto a esas etiquetas y verificar el resultado antes de usarlo**; no publicar contenido distinto bajo una etiqueta ya usada. Las etiquetas fijas del manifiesto actual corresponden a las imágenes ya construidas y probadas en este laboratorio, no a imágenes publicadas en Docker Hub.

## Despliegue completo CNA en un comando (infraestructura preparada)

Desde PowerShell, en un checkout limpio de esta rama:

```powershell
git clone --branch tp2-cloud-native https://github.com/SofiaMereles/tp-arqweb-equipo03.git
Set-Location tp-arqweb-equipo03
./cna/deploy/stack-completo/empaquetar.ps1
scp ./tmp/f6-despliegue-completo.tar.gz arqweb@192.168.145.129:~/
scp ./tmp/f6-despliegue-completo.tar.gz arqweb@192.168.145.130:~/
```

En **ambas VM**, extraer en una carpeta de trabajo (no sobre datos de aplicación):

```bash
mkdir -p ~/tp2-despliegue
 tar -xzf ~/f6-despliegue-completo.tar.gz -C ~/tp2-despliegue
cd ~/tp2-despliegue
```

En **VM-2**, una vez, comprobar imágenes/volúmenes y filtro privado:

```bash
sudo bash cna/deploy/stack-completo/preparar-worker.sh
```

En **VM-1**, el comando de despliegue es:

```bash
sudo bash cna/deploy/stack-completo/desplegar-manager.sh
```

Verifica fuente Git/hashes, secretos y configs externos; aplica un `docker stack deploy` de diez servicios y espera sus healthchecks; configura gateway, comprueba TLS, login y cuatro rutas protegidas. Conserva datos y credenciales. [Detalle y límites](deploy/stack-completo/README.md).

Las imágenes de S1/S2/puente actuales son `1.1.0-f52dbd6-65e9ef98f880`, con SDK OpenTelemetry desplegado. El manifiesto conserva el endpoint privado OTLP. La actualización incremental C3 está verificada; **no se atribuye a ella una nueva repetición F6-E16 desde Git**. La evidencia original F6-E16 conserva su commit de ejecución.

## Recrear la observabilidad que ya usamos (C3 parcial)

Configuración: [observability/](observability/README.md). Procedimientos detallados: [C3](deploy/fase7/c3-observabilidad/README.md).

Desde la raíz del checkout:

```powershell
python cna/deploy/fase7/empaquetar-c3.py
scp ./tmp/c3-observabilidad-logs.tar.gz arqweb@192.168.145.129:~/
scp ./tmp/c3-observabilidad-logs.tar.gz arqweb@192.168.145.130:~/
```

En ambas VM: `mkdir -p ~/tp2-c3` y `tar -xzf ~/c3-observabilidad-logs.tar.gz -C ~/tp2-c3`.

| Orden | Nodo | Comando con ruta `~/tp2-c3/c3-observabilidad/` |
|---|---|---|
| 1 | VM-1 | `sudo bash instalar-base-vm1.sh` (elegir contraseña privada Grafana) |
| 2 | VM-1 | `sudo bash instalar-loki-vm1.sh` |
| 3 | VM-1 | `sudo bash instalar-correlacion-vm1.sh` |
| 4 | VM-1 | `sudo bash instalar-jaeger-vm1.sh` |
| 5 | VM-2 | `sudo bash preparar-colas-worker.sh` y `sudo bash instalar-agente-logs.sh` |
| 6 | VM-1 | `sudo bash desplegar-colas-manager.sh` |

La tabla indica nombres de script; ejecutarlos con su ruta completa o entrar primero a la carpeta. En BookStack, editar el Webhook existente para usar el archivo privado `bookstack-webhook-gateway-url.txt`, mantener los tres eventos y el token: la notificación pasa por Nginx local `127.0.0.1:9085` antes del puente. No crear un segundo Webhook duplicado ni adjuntar la URL privada.

Para preparar imágenes con SDK desde las fuentes: `python cna/deploy/fase7/empaquetar-trazas.py`, copiar el paquete generado a VM-2 y ejecutar su `preparar-trazas-worker.sh`. Los nombres generados incluyen commit/hash; copiar sus metadatos públicos al paquete C3 antes de ejecutar `actualizar-trazas-manager.py` en VM-1 y reconciliar los pines del manifiesto como se explicó arriba. La actualización ya ejecutada en el laboratorio queda respaldada en las evidencias PRE-F7-C3. No usar esa salida como traza real.

Acceso desde una terminal PowerShell que se deja abierta:

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:13300:127.0.0.1:3000 -L 127.0.0.1:13686:127.0.0.1:16686 arqweb@192.168.145.129
```

Grafana: http://127.0.0.1:13300 (usuario `sofi`, contraseña elegida localmente). Jaeger: http://127.0.0.1:13686. No abrir estas UI al exterior. Las trazas Jaeger son transitorias; exportar JSON/captura de cada ensayo.

## Verificación y evidencias

- [Contratos](contracts/README.md): desde `cna/contracts`, `pnpm install --frozen-lockfile --ignore-scripts` y `pnpm run validate`.
- [Servicios y pruebas automatizadas](services/README.md): un comando unittest por suite o por imagen; las dependencias reales se verifican en las evidencias, no con mocks.
- [C4 y secuencias](docs/diagramas/a4/README.md), [ADR](docs/adr/README.md), [migración/riesgos](docs/a5/).
- [Evidencias originales](docs/evidencias/README.md), [Fase 7](docs/evidencias/fase7/README.md), [matriz P26–P62](docs/matriz-pruebas.csv).
- Los scripts C1/C2 producen fallos/carga reales y no deben ejecutarse indiscriminadamente. Seguir los procedimientos del informe, guardar salida original y restaurar el perfil al terminar.

F7-E10 observado: `{project="cna"} | json | request_id="11f451975baf022b0fc666c2c78dd66e"` en Grafana Explore/Loki. El mismo ID aparece en gateway POST 202, puente `event_published`, S1 `event_applied` y S2 `event_recorded`. **Esto son logs correlacionados, no todavía F7-E11.**

## Secretos y entrega

Nunca versionar `.env` real, tokens, cookies, claves privadas, backups, volúmenes o datos de Loki. Las contraseñas de Grafana y los tokens del laboratorio están fuera del checkout; los secretos CNA se montan con Docker secrets. Las rutas de archivo privado y los nombres de secretos son referencias, no valores. `.env.example` y los locks/configuraciones públicas sí se pueden versionar.

El PDF es el único artefacto publicado del informe en `cna/INFORME.pdf`; sus fuentes están en `docs/informe/`. La matriz mantiene pendientes explícitos. La etiqueta final `v2.0.0` y la demo de 15 minutos quedan para C5 cuando se cierre el TP, no para esta consolidación parcial.

# ARQ-WEB 2026 · Equipo 03 · BookStack Cloud Native

**[Abrir informe integrado en PDF](cna/INFORME.pdf)** · **[Desplegar y reproducir el TP II](cna/README.md)** · [Fuentes LaTeX](cna/docs/informe/README.md)

Integrantes: **Sofia Mereles, Alba Martinez y Guillermo Gonzalez**.

Repositorio oficial: [SofiaMereles/tp-arqweb-equipo03](https://github.com/SofiaMereles/tp-arqweb-equipo03). Rama de trabajo: [`tp2-cloud-native`](https://github.com/SofiaMereles/tp-arqweb-equipo03/tree/tp2-cloud-native); [todas las ramas](https://github.com/SofiaMereles/tp-arqweb-equipo03/branches).

| Etapa | Estado |
|---|---|
| TP I, Fases 1–4 | LNMP, TLS, seguridad y línea base documentados |
| TP II, Fase 5 | A1–A5 documentados |
| TP II, Fase 6 | B1–B5 verificados; F6-E16 desde fuente Git |
| Fase 7 C1/C2 | Experimentos y mediciones documentados, con limitaciones explícitas |
| Fase 7 C3 | F7-E9/F7-E10 verificadas; SDK/Jaeger desplegados, traza real y alerta pendientes |
| Fase 7 C4/C5 | Pendientes; no se declara entrega final |

```text
cna/
├── INFORME.pdf        # Documento que debe abrir el profesor
├── README.md          # Entorno, preparación y despliegue
├── services/          # Código, Dockerfiles y pruebas
├── contracts/         # OpenAPI y AsyncAPI
├── deploy/            # Manifiestos y scripts operativos
├── observability/     # Tableros, fuentes, colectores y estado de reglas
└── docs/              # Informe fuente, ADR, C4, secuencias, matriz y evidencias
```

`config/`, `scripts/` y las imágenes en `docs/informe/` conservan el TP I. La guía y la aplicación evolucionada del TP II están en `cna/`. La etiqueta **v2.0.0** se reserva al commit de entrega final; no se creó para este avance parcial.

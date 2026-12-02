# Registro de uso de IA

Se utilizó OpenAI Codex como asistente para revisar el repositorio del TP II,
diseñar la persistencia de webhooks, implementar R1, redactar la documentación
y preparar y ejecutar pruebas de la Fase 1.

El usuario aprobó el diagnóstico inicial y proporcionó los requisitos
oficiales que fijan las rutas, la firma HTTP, el límite de intentos y las
pruebas de aceptación. Las decisiones de implementación y sus motivos se
registran en [ADR-011](adr/ADR-011-entrega-webhooks.md). Las pruebas T1–T4 son los criterios de aceptación de la Fase 2.

## Fase 2

Codex implementó el consumidor JetStream, el worker HTTP firmado, las
reservas persistentes y la publicación a DLQ. Preparó el receptor HTTP
de pruebas, el runner de integración y la validación con PostgreSQL,
NATS JetStream y Nginx. También actualizó los contratos y la documentación.
El código de pruebas comprueba resultados del receptor, el historial
de la API y los mensajes del broker real.

## Fase 3

Codex preparó los objetivos Make, los informes JUnit, el verificador y el
workflow de GitHub Actions. También organizó el material del examen e
implementó la preparación de Swarm y el guion de evidencias operativas.
Los resultados de pruebas se obtienen de los informes generados. Las
ediciones operativas y la aprobación de GitHub Actions requieren una
ejecución en sus respectivos entornos.

## Revisión previa al primer commit

El operador ejecutó la aceptación definitiva y comunicó el resultado de
T3 por consola. Codex contrastó los tres JUnit con el JSON de verificación.
Los informes registran **110/110 aprobadas**, con 100 unitarias, 2 de
gateway y 8 de entregas. Gateway y entregas se ejecutaron mediante Docker
Compose. El verificador terminó con código 0 y registró R1–R5 y T1–T4
como aprobados, con cero errores, fallos u omisiones en las tres suites.
El operador reportó una diferencia de **0,173 s** entre recepciones en
T3. El XML confirma que T3 pasó y la medición puntual procede de consola.

## Cierre de evidencias operativas

El operador realizó las ediciones reales y recuperó los registros de
Docker para E1-02. Codex usó Git para comprobar la rama y el alcance de
los cambios, SHA-256 para verificar la integridad de los originales y
un visor local para revisar las dos capturas. Contrastó el colector con
el logger de notify-svc, corrigió la lectura de stderr y usó Python y
`unittest` para probar la corrección con un subproceso local. La
conciliación offline leyó los tres archivos de E1-02 y reprodujo 30
intentos y cinco recuperaciones. Las firmas se validaron en el receptor
durante la ejecución real y quedaron registradas en las recepciones.

Codex contrastó la implementación, ADR, contratos, diagrama y cobertura
R1–R5 mediante los archivos del repositorio. Validó sintaxis de Python y
YAML, comprobó el diff y revisó los archivos de entrega mediante
patrones de credenciales y revisión visual de capturas. Las pruebas
offline de cierre se realizaron sin nuevas ediciones ni intervenciones
en las VM. También se volvieron a comprobar los SHA-256 de los tres
JUnit y su correspondencia con las 110 pruebas aprobadas en el informe
existente. La ejecución de GitHub Actions queda pendiente.

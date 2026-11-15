# Informe integrado TP I + TP II

**PDF para el profesor:** [cna/INFORME.pdf](../../INFORME.pdf).

Fuente principal: [main.tex](main.tex). Conserva la plantilla TP I y continúa secciones, figuras, tablas y P26–P62. Incluye Fases 5/6, C1/C2 y avance real C3. F7-E11/F7-E12, C4 y C5 siguen pendientes; no es la entrega final v2.0.0.

Desde la raíz del repositorio en PowerShell:

```powershell
./cna/docs/informe/compilar.ps1
```

Requiere pdfLaTeX (MiKTeX o TeX Live); compila dos veces y publica el resultado en `cna/INFORME.pdf`. En Linux: desde esta carpeta ejecutar dos veces `pdflatex -interaction=nonstopmode -halt-on-error -jobname=Informe_TP_I_II main.tex` y copiar el PDF a `../../INFORME.pdf`.

Mantener el checkout completo: las evidencias TP II están en `cna/docs/evidencias/` y las imágenes históricas TP I siguen en `docs/informe/Informe Final/`. Los fuentes `.tex` fueron trasladados aquí; no editar fuentes duplicados ni el PDF a mano. La matriz editable es `cna/docs/matriz-pruebas.csv`; su representación en el informe es `matriz-tp2.tex`.

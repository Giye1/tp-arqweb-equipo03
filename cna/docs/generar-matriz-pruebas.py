"""Regenera la matriz LaTeX P26-P62 desde su CSV editable."""
import csv
from pathlib import Path


def escape(value):
    substitutions = {'\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '$': r'\$',
                     '#': r'\#', '_': r'\_', '{': r'\{', '}': r'\}', '×': r'$\times$'}
    return ''.join(substitutions.get(char, char) for char in value)


def main():
    folder = Path(__file__).resolve().parent
    with (folder/'matriz-pruebas.csv').open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert [row['prueba'] for row in rows] == ['P'+str(n) for n in range(26, 63)]
    assert len({row['evidencia'] for row in rows}) == len(rows)
    text = r'''% Generado por cna/docs/generar-matriz-pruebas.py
\clearpage
\subsection{Matriz consolidada TP II: P26 a P62 (avance)}
La numeración sigue la Tabla 11 de la guía. Se conservan los resultados
históricos y sus salvedades; las cuatro últimas pruebas siguen pendientes.
P59 tiene instrumentación desplegada, pero no se acredita sin traza real.
El cierre de la matriz, la demo y la defensa de C5 todavía no se declaran completos.
El CSV editable y las ubicaciones de evidencias están en \path{cna/docs/matriz-pruebas.csv}.
\begingroup\small\sloppy
\begin{xltabular}{\textwidth}{p{0.7cm}p{1.5cm}Xp{3.2cm}}
\caption{Matriz TP II. Verificado indica resultado documentado; Medido no implica rendimiento exitoso.}\\
\toprule Prueba & Evidencia & Ítem y comprobación & Estado\\\midrule
\endfirsthead
\toprule Prueba & Evidencia & Ítem y comprobación & Estado\\\midrule
\endhead
\bottomrule\endfoot
'''
    for row in rows:
        fields = (row['prueba'], row['evidencia'], row['item']+': '+row['descripcion'], row['estado'])
        text += ' & '.join(escape(v) for v in fields) + r' \\' + '\n'
    text += '\\end{xltabular}\n\\endgroup\n'
    (folder/'informe/matriz-tp2.tex').write_text(text, encoding='utf-8', newline='\n')
    print('Matriz correlativa generada:', len(rows), 'pruebas; pendientes P59-P62.')


if __name__ == '__main__':
    main()

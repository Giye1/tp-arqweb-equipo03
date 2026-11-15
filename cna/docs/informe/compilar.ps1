$ErrorActionPreference = 'Stop'
$engineCommand = Get-Command pdflatex -ErrorAction SilentlyContinue
if ($engineCommand) { $engine = $engineCommand.Source } else {
    $engine = Join-Path $env:LOCALAPPDATA 'Programs/MiKTeX/miktex/bin/x64/pdflatex.exe'
    if (-not (Test-Path -LiteralPath $engine)) { throw 'Instalar MiKTeX o TeX Live y agregar pdflatex al PATH.' }
}
Push-Location $PSScriptRoot
try {
    foreach ($pass in 1..2) {
        & $engine -interaction=nonstopmode -halt-on-error -jobname=Informe_TP_I_II main.tex *> "compilacion-$pass.log"
        if ($LASTEXITCODE -ne 0) {
            Get-Content "compilacion-$pass.log" -Tail 25
            throw 'Falló la compilación del informe.'
        }
    }
    $published = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../INFORME.pdf'))
    Copy-Item -LiteralPath 'Informe_TP_I_II.pdf' -Destination $published -Force
    Write-Output "Informe publicado: $published"
} finally { Pop-Location }

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
Push-Location $repo
try {
    $dirty = git status --porcelain -- cna/deploy
    if ($LASTEXITCODE -ne 0) { throw 'No fue posible consultar Git.' }
    if ($dirty) { throw 'Primero guardar los cambios de cna/deploy en un commit: el paquete debe salir de Git.' }
    $commit = (git rev-parse HEAD).Trim()
    $archive = Join-Path $repo 'tmp\f6-despliegue-completo.tar'
    New-Item -ItemType Directory -Force -Path (Split-Path $archive) | Out-Null
    git archive --format=tar --output=$archive HEAD cna/deploy
    if ($LASTEXITCODE -ne 0) { throw 'git archive fallo.' }
    $runtimePython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (-not (Test-Path -LiteralPath $runtimePython)) { $runtimePython = 'python' }
    & $runtimePython (Join-Path $PSScriptRoot 'sellar-paquete.py') $archive $commit
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo sellar el paquete.' }
} finally {
    Pop-Location
}

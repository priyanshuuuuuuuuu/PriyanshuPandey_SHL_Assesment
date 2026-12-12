# Run from PowerShell. The console supervises both processes; Ctrl+C stops them.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$chatPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $chatPython)) {
    throw 'Create .venv and install requirements-ui.txt first. See README.md.'
}
& $chatPython 'scripts/run_chat.py'
exit $LASTEXITCODE

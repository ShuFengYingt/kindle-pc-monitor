$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
if (-not $Python) {
    throw 'Python 3.11+ was not found. Run Install.ps1 for automatic setup.'
}

Set-Location $Root
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    & $Python -m venv .venv
}
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
Write-Host "Setup complete."

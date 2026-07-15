$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\pythonw.exe"
$Server = Join-Path $Root "monitor_server_native.py"
$Config = Get-Content -Raw -LiteralPath (Join-Path $Root 'config.local.json') | ConvertFrom-Json

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Missing virtual environment. Run setup-monitor.ps1 first."
}

# Detach the server so this launcher exits instead of keeping PowerShell resident.
Start-Process `
    -FilePath $Python `
    -ArgumentList @($Server, "--port", [string]$Config.port) `
    -WorkingDirectory $Root `
    -WindowStyle Hidden

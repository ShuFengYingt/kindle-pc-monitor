param([switch]$RestoreAidaConfig)

$ErrorActionPreference = 'Stop'
$adminScript = Join-Path $PSScriptRoot 'uninstall-admin.ps1'
$arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $adminScript + '"'
if ($RestoreAidaConfig) { $arguments += ' -RestoreAidaConfig' }
$process = Start-Process `
    -FilePath 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
    -ArgumentList $arguments `
    -Verb RunAs `
    -WindowStyle Hidden `
    -PassThru `
    -Wait
if ($process.ExitCode -ne 0) { throw "Uninstall failed with exit code $($process.ExitCode)" }
Write-Host 'Kindle PC Monitor tasks and firewall rules were removed.' -ForegroundColor Green
Write-Host 'The Kindle extension and project directory were left in place.'

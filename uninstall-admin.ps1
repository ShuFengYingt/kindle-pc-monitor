param([switch]$RestoreAidaConfig)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$configPath = Join-Path $root 'config.local.json'
$config = if (Test-Path $configPath) { Get-Content -Raw $configPath | ConvertFrom-Json } else { $null }

foreach ($name in 'KindleMonitor-Server','KindleMonitor-AIDA64','KindleMonitor-Light-Constant','KindleMonitor-Light-Immersive') {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
}
Get-Process aida64 -ErrorAction SilentlyContinue | Stop-Process -Force
Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$root*" } | Stop-Process -Force
Get-NetFirewallRule -DisplayName 'Kindle PC Monitor *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule

if ($RestoreAidaConfig -and $config -and $config.aida_backup -and (Test-Path -LiteralPath $config.aida_backup)) {
    Copy-Item -LiteralPath $config.aida_backup -Destination $config.aida_ini -Force
}

$bridgeDir = 'C:\Program Files\KindleMonitor'
if (Test-Path -LiteralPath $bridgeDir) {
    Remove-Item -LiteralPath $bridgeDir -Recurse -Force
}

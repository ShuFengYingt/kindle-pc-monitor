param([int]$Port = 8765)

$ErrorActionPreference = 'Stop'

$ruleName = "Kindle PC Monitor $Port"
$resultFile = Join-Path $PSScriptRoot 'firewall-result.txt'

Remove-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
New-NetFirewallRule `
    -DisplayName $ruleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $Port `
    -Profile Any `
    -RemoteAddress LocalSubnet | Out-Null

Set-Content -LiteralPath $resultFile -Value 'OK' -Encoding ASCII

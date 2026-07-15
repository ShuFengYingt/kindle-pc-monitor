param(
    [int]$Port = 8765,
    [switch]$EnableColorfulLighting
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$configPath = Join-Path $root 'config.local.json'
$resultPath = Join-Path $root '.install-result.json'

try {
    if (-not (Test-Path -LiteralPath $configPath)) {
        throw 'config.local.json is missing.'
    }
    $config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
    $pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
    $server = Join-Path $root 'monitor_server_native.py'
    if (-not (Test-Path -LiteralPath $pythonw)) {
        throw "Virtual environment is missing: $pythonw"
    }

    Stop-ScheduledTask -TaskName 'KindleMonitor-Server' -ErrorAction SilentlyContinue
    Stop-ScheduledTask -TaskName 'KindleMonitor-AIDA64' -ErrorAction SilentlyContinue
    Get-Process aida64 -ErrorAction SilentlyContinue | Stop-Process -Force

    $optimization = & (Join-Path $root 'optimize-aida.ps1') -IniPath ([string]$config.aida_ini)
    $config | Add-Member -NotePropertyName aida_backup -NotePropertyValue ([string]$optimization.BackupPath) -Force
    $config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $configPath -Encoding UTF8

    & (Join-Path $root 'setup-aida-startup-admin.ps1')

    $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $serverAction = New-ScheduledTaskAction `
        -Execute $pythonw `
        -Argument ('"' + $server + '" --port ' + $Port) `
        -WorkingDirectory $root
    $serverTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $serverPrincipal = New-ScheduledTaskPrincipal `
        -UserId $user `
        -LogonType Interactive `
        -RunLevel Limited
    $serverSettings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask `
        -TaskName 'KindleMonitor-Server' `
        -Action $serverAction `
        -Trigger $serverTrigger `
        -Principal $serverPrincipal `
        -Settings $serverSettings `
        -Description 'Serve low-overhead hardware metrics to a Kindle dashboard' `
        -Force | Out-Null

    & (Join-Path $root 'setup-monitor-firewall-admin.ps1') -Port $Port

    if ($EnableColorfulLighting) {
        & (Join-Path $root 'integrations\colorful-igame\setup-admin.ps1')
        if ($LASTEXITCODE -ne 0) {
            throw 'The optional Colorful iGame/自在星球 adapter setup failed.'
        }
    }
    else {
        foreach ($name in 'KindleMonitor-Light-Constant','KindleMonitor-Light-Immersive') {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
        }
        Remove-Item -LiteralPath 'C:\Program Files\KindleMonitor\igame-lighting-bridge.exe' -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath 'C:\ProgramData\KindleMonitor\lighting-status.json' -Force -ErrorAction SilentlyContinue
    }

    Start-ScheduledTask -TaskName 'KindleMonitor-AIDA64'
    Start-ScheduledTask -TaskName 'KindleMonitor-Server'

    [pscustomobject]@{
        ok = $true
        port = $Port
        lighting_provider = if ($EnableColorfulLighting) { 'colorful_igame' } else { 'none' }
        aida_backup = [string]$optimization.BackupPath
    } | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
    exit 0
}
catch {
    [pscustomobject]@{
        ok = $false
        error = $_.Exception.ToString()
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $resultPath -Encoding UTF8
    exit 1
}

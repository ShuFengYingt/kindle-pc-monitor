$ErrorActionPreference = 'Stop'

$workspace = $PSScriptRoot
$launcher = Join-Path $workspace 'start-aida-background.ps1'
$powershell = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $launcher + '"'

$action = New-ScheduledTaskAction `
    -Execute $powershell `
    -Argument $arguments `
    -WorkingDirectory $workspace
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal `
    -UserId $user `
    -LogonType S4U `
    -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName 'KindleMonitor-AIDA64' `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description 'Start and recover AIDA64 sensor output for the Kindle performance monitor' `
    -Force | Out-Null

# AIDA64's own task starts a second, visible instance. This monitor owns startup.
$nativeTask = Get-ScheduledTask -TaskName 'AIDA64 AutoStart' -ErrorAction SilentlyContinue
if ($nativeTask) {
    Disable-ScheduledTask -TaskName 'AIDA64 AutoStart' | Out-Null
}

Start-ScheduledTask -TaskName 'KindleMonitor-AIDA64'
'OK' | Set-Content -LiteralPath (Join-Path $workspace 'aida-startup-result.txt') -Encoding UTF8

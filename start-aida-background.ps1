$ErrorActionPreference = 'Stop'

$configPath = Join-Path $PSScriptRoot 'config.local.json'
if (-not (Test-Path -LiteralPath $configPath)) {
    throw 'Missing config.local.json. Run Install.ps1 first.'
}
$config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
$exe = [string]$config.aida_exe
if (-not (Test-Path -LiteralPath $exe)) {
    throw "AIDA64 executable not found: $exe"
}
$registry = 'HKCU:\Software\FinalWire\AIDA64\SensorValues'

Add-Type @'
using System;
using System.Runtime.InteropServices;

public static class AidaWindowControl
{
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool ShowWindowAsync(IntPtr hWnd, int command);
}
'@

function Get-AidaHeartbeat {
    return (Get-ItemProperty -Path $registry -ErrorAction SilentlyContinue).'Value.STIME'
}

function Minimize-AidaToTray([System.Diagnostics.Process]$process) {
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $process.Refresh()
        if ($process.HasExited) { return }
        if ($process.MainWindowHandle -ne [IntPtr]::Zero) {
            # WM_SYSCOMMAND + SC_MINIMIZE lets AIDA64 honor MinimizeToTray=1.
            [void][AidaWindowControl]::PostMessage(
                $process.MainWindowHandle,
                0x0112,
                [IntPtr]0xF020,
                [IntPtr]::Zero
            )
            return
        }
        Start-Sleep -Milliseconds 500
    }
}

function Suppress-AidaWindow([System.Diagnostics.Process]$process, [int]$milliseconds) {
    $deadline = [DateTime]::UtcNow.AddMilliseconds($milliseconds)
    do {
        $process.Refresh()
        if ($process.HasExited) { return }
        if ($process.MainWindowHandle -ne [IntPtr]::Zero) {
            # SW_HIDE is stronger than minimizing: it also suppresses any
            # startup-time re-show while AIDA initializes its sensor engine.
            [void][AidaWindowControl]::ShowWindowAsync($process.MainWindowHandle, 0)
        }
        Start-Sleep -Milliseconds 20
    }
    while ([DateTime]::UtcNow -lt $deadline)
}

function Set-AidaPriority([System.Diagnostics.Process]$process) {
    try {
        $process.Refresh()
        if (-not $process.HasExited) {
            # Keep sensor polling away from latency-sensitive game threads.
            $process.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal
        }
    }
    catch {
        # Priority is an optimization; failure must not prevent sensor recovery.
    }
}

$process = Get-Process aida64 -ErrorAction SilentlyContinue | Select-Object -First 1

if ($process) {
    # Hide first; heartbeat validation must never leave the main window visible.
    Set-AidaPriority $process
    Suppress-AidaWindow $process 1000

    # Do not restart a healthy instance when the task is invoked at logon or manually.
    $before = Get-AidaHeartbeat
    $healthy = $false
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
        Start-Sleep -Seconds 1
        $heartbeat = Get-AidaHeartbeat
        if ($heartbeat -and $heartbeat -ne $before) {
            $healthy = $true
            break
        }
    }

    if ($healthy) {
        Set-AidaPriority $process
        Suppress-AidaWindow $process 500
        exit 0
    }

    Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    $process.WaitForExit(5000) | Out-Null
}

$before = Get-AidaHeartbeat
$process = Start-Process -FilePath $exe -ArgumentList '/SILENT' -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden -PassThru
Set-AidaPriority $process
# Suppress the first visible frame before waiting for sensor initialization.
Suppress-AidaWindow $process 7000
$recovered = $false

for ($attempt = 0; $attempt -lt 25; $attempt++) {
    Start-Sleep -Seconds 1
    $heartbeat = Get-AidaHeartbeat
    if ($heartbeat -and $heartbeat -ne $before) {
        $recovered = $true
        break
    }
}

if (-not $recovered) {
    throw 'AIDA64 registry heartbeat did not recover within 25 seconds.'
}

Set-AidaPriority $process
Suppress-AidaWindow $process 1000

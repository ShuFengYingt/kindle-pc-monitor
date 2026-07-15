$ErrorActionPreference = "Stop"

$resultFile = Join-Path $PSScriptRoot "lighting-task-setup-result.txt"
$installDir = "C:\Program Files\KindleMonitor"
$dataDir = "C:\ProgramData\KindleMonitor"
$sourceBridge = Join-Path $PSScriptRoot "igame-lighting-bridge.v6.cs"
$installedBridge = Join-Path $installDir "igame-lighting-bridge.exe"
$igameDir = "C:\Program Files\iGameCenter"
$compiler = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

try {
    New-Item -ItemType Directory -Force -Path $installDir, $dataDir | Out-Null
    foreach ($required in @(
        $sourceBridge,
        $compiler,
        (Join-Path $igameDir 'EasyPipes.dll'),
        (Join-Path $igameDir 'iGameAPI.Contracts.dll'),
        (Join-Path $igameDir 'iGameCenter.Contracts.dll')
    )) {
        if (-not (Test-Path -LiteralPath $required)) {
            throw "Required lighting build input not found: $required"
        }
    }
    & $compiler `
        /nologo `
        /target:exe `
        /platform:anycpu `
        "/out:$installedBridge" `
        /reference:System.ServiceProcess.dll `
        "/reference:$(Join-Path $igameDir 'EasyPipes.dll')" `
        "/reference:$(Join-Path $igameDir 'iGameAPI.Contracts.dll')" `
        "/reference:$(Join-Path $igameDir 'iGameCenter.Contracts.dll')" `
        $sourceBridge
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $installedBridge)) {
        throw "Lighting bridge compilation failed with exit code $LASTEXITCODE"
    }

    & icacls.exe $dataDir /inheritance:r /grant:r `
        '*S-1-5-18:(OI)(CI)F' `
        '*S-1-5-32-544:(OI)(CI)F' `
        '*S-1-5-32-545:(OI)(CI)RX' | Out-Null

    $principal = New-ScheduledTaskPrincipal `
        -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
        -LogonType Interactive `
        -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet `
        -Hidden `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 1) `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries

    $definitions = @(
        @{
            Name = "KindleMonitor-Light-Constant"
            Mode = "constant"
            Description = "Kindle PC Monitor: apply the current iGameCenter static lighting preset."
        },
        @{
            Name = "KindleMonitor-Light-Immersive"
            Mode = "immersive"
            Description = "Kindle PC Monitor: enable iGameCenter screen-capture immersive lighting."
        }
    )

    foreach ($definition in $definitions) {
        $action = New-ScheduledTaskAction `
            -Execute $installedBridge `
            -Argument $definition.Mode `
            -WorkingDirectory $installDir
        Register-ScheduledTask `
            -TaskName $definition.Name `
            -Action $action `
            -Principal $principal `
            -Settings $settings `
            -Description $definition.Description `
            -Force | Out-Null
    }

    $hash = (Get-FileHash -LiteralPath $installedBridge -Algorithm SHA256).Hash
    @(
        "SUCCESS"
        "bridge=$installedBridge"
        "sha256=$hash"
        "constant_task=KindleMonitor-Light-Constant"
        "immersive_task=KindleMonitor-Light-Immersive"
    ) | Set-Content -LiteralPath $resultFile -Encoding UTF8
    exit 0
}
catch {
    @(
        "FAILED"
        $_.Exception.ToString()
    ) | Set-Content -LiteralPath $resultFile -Encoding UTF8
    exit 1
}

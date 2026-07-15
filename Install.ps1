param(
    [string]$Aida64Path,
    [string]$KindleDrive,
    [int]$Port = 8765,
    [switch]$EnableColorfulLighting,
    # Retained for command-line compatibility. Lighting is now opt-in, so this
    # switch has no effect unless combined with the conflicting opt-in switch.
    [switch]$SkipLighting,
    [switch]$KindleOnly
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$configPath = Join-Path $root 'config.local.json'

function Find-Python {
    $candidates = @()
    $command = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($command) { $candidates += $command.Source }
    $candidates += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName
    foreach ($candidate in $candidates | Select-Object -Unique) {
        try {
            $version = & $candidate -c 'import sys; print(sys.version_info.major * 100 + sys.version_info.minor)'
            if ([int]$version -ge 311) { return $candidate }
        }
        catch { }
    }
    return $null
}

function Find-Aida64([string]$requested) {
    if ($requested) {
        $resolved = (Resolve-Path -LiteralPath $requested -ErrorAction Stop).Path
        if ((Get-Item -LiteralPath $resolved).PSIsContainer) {
            $resolved = Join-Path $resolved 'aida64.exe'
        }
        if (Test-Path -LiteralPath $resolved) { return $resolved }
    }
    # Reuse a previous successful installation when upgrading in place. This
    # is especially important for the S4U setup, whose Session 0 process path
    # is not always readable from the interactive desktop.
    if (Test-Path -LiteralPath $configPath) {
        try {
            $existing = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
            if ($existing.aida_exe -and (Test-Path -LiteralPath ([string]$existing.aida_exe))) {
                return [string]$existing.aida_exe
            }
        }
        catch { }
    }
    $process = Get-Process aida64 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($process -and $process.Path) { return $process.Path }
    $nativeTask = Get-ScheduledTask -TaskName 'AIDA64 AutoStart' -ErrorAction SilentlyContinue
    if ($nativeTask -and (Test-Path -LiteralPath $nativeTask.Actions.Execute)) {
        return $nativeTask.Actions.Execute
    }
    $known = @(
        "$env:ProgramFiles\FinalWire\AIDA64\aida64.exe",
        "${env:ProgramFiles(x86)}\FinalWire\AIDA64\aida64.exe"
    )
    foreach ($candidate in $known) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) { return $candidate }
    }
    throw 'AIDA64 was not found. Re-run with -Aida64Path "C:\path\to\aida64.exe".'
}

function Get-LanIPv4 {
    $routes = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
        Where-Object { $_.NextHop -ne '0.0.0.0' } |
        Sort-Object RouteMetric,InterfaceMetric
    foreach ($route in $routes) {
        $address = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -ne '127.0.0.1' } |
            Select-Object -First 1
        if ($address) { return $address.IPAddress }
    }
    throw 'No LAN IPv4 address was found.'
}

function Find-KindleDrive([string]$requested) {
    if ($requested) {
        $drive = $requested.TrimEnd('\')
        if (Test-Path -LiteralPath ($drive + '\')) { return $drive }
        throw "Kindle drive does not exist: $requested"
    }
    $disk = Get-CimInstance Win32_LogicalDisk | Where-Object { $_.VolumeName -eq 'Kindle' } | Select-Object -First 1
    if ($disk) { return $disk.DeviceID }
    return $null
}

function Sync-Kindle([string]$drive, [string]$serverUrl) {
    $source = Join-Path $root 'kindle-extension\pcmonitor'
    $target = Join-Path ($drive + '\') 'extensions\pcmonitor'
    foreach ($directory in $target,(Join-Path $target 'bin'),(Join-Path $target 'assets'),(Join-Path $target 'assets\fonts')) {
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
    }
    foreach ($file in 'config.xml','menu.json') {
        Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $target $file) -Force
    }
    if (-not (Test-Path -LiteralPath (Join-Path $target 'settings.conf'))) {
        Copy-Item -LiteralPath (Join-Path $source 'settings.conf') -Destination (Join-Path $target 'settings.conf')
    }
    foreach ($file in 'overview.png','cpu.png','gpu.png','network.png','settings.png','manifest.json') {
        Copy-Item -LiteralPath (Join-Path $source "assets\$file") -Destination (Join-Path $target "assets\$file") -Force
    }
    foreach ($file in 'regular.ttf','bold.ttf','OFL.txt') {
        Copy-Item -LiteralPath (Join-Path $source "assets\fonts\$file") -Destination (Join-Path $target "assets\fonts\$file") -Force
    }
    foreach ($file in 'pcmonitor-native','clock-render','start.sh','stop.sh','monitor-supervisor.sh') {
        Copy-Item -LiteralPath (Join-Path $source "bin\$file") -Destination (Join-Path $target "bin\$file") -Force
    }
    Set-Content -LiteralPath (Join-Path $target 'server_url.txt') -Value $serverUrl -Encoding ASCII
    return $target
}

if ($KindleOnly) {
    if (-not (Test-Path -LiteralPath $configPath)) { throw 'Run the full installer before -KindleOnly.' }
    $config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
}
else {
    if ($EnableColorfulLighting -and $SkipLighting) {
        throw 'Use either -EnableColorfulLighting or -SkipLighting, not both.'
    }
    $python = Find-Python
    if (-not $python) {
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if (-not $winget) { throw 'Python 3.11+ is required and winget is unavailable.' }
        & $winget.Source install --id Python.Python.3.13 --exact --source winget `
            --accept-package-agreements --accept-source-agreements --silent --disable-interactivity
        if ($LASTEXITCODE -ne 0) { throw "Python installation failed with exit code $LASTEXITCODE" }
        $python = Find-Python
        if (-not $python) { throw 'Python was installed but could not be located. Open a new terminal and retry.' }
    }

    $venvPython = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        & $python -m venv (Join-Path $root '.venv')
    }
    & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }

    $aidaExe = Find-Aida64 $Aida64Path
    $aidaIni = Join-Path (Split-Path $aidaExe) 'aida64.ini'
    if (-not (Test-Path -LiteralPath $aidaIni)) { throw "AIDA64 INI was not found: $aidaIni" }
    $igamePath = 'C:\Program Files\iGameCenter'
    if ($EnableColorfulLighting -and -not (Test-Path -LiteralPath $igamePath)) {
        throw "The optional Colorful iGame/自在星球 adapter was requested, but iGame Center was not found: $igamePath"
    }
    $lightingProvider = if ($EnableColorfulLighting) { 'colorful_igame' } else { 'none' }
    $config = [ordered]@{
        version = 2
        install_root = $root
        aida_exe = $aidaExe
        aida_ini = $aidaIni
        port = $Port
        lighting_provider = $lightingProvider
        lighting_enabled = [bool]$EnableColorfulLighting
    }
    $config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $configPath -Encoding UTF8

    $adminScript = Join-Path $root 'install-admin.ps1'
    $arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $adminScript + '" -Port ' + $Port
    if ($EnableColorfulLighting) { $arguments += ' -EnableColorfulLighting' }
    $elevated = Start-Process `
        -FilePath 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
        -ArgumentList $arguments `
        -Verb RunAs `
        -WindowStyle Hidden `
        -PassThru `
        -Wait
    if ($elevated.ExitCode -ne 0) {
        $resultPath = Join-Path $root '.install-result.json'
        $detail = if (Test-Path $resultPath) { (Get-Content -Raw $resultPath | ConvertFrom-Json).error } else { 'No result file.' }
        throw "Administrator setup failed: $detail"
    }

    $deadline = (Get-Date).AddSeconds(45)
    $healthy = $false
    do {
        Start-Sleep -Seconds 1
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            $healthy = $null -ne $health.cpu_temp_c
        }
        catch { }
    } while (-not $healthy -and (Get-Date) -lt $deadline)
    if (-not $healthy) { throw 'The PC monitor API did not become healthy within 45 seconds.' }
}

$ip = Get-LanIPv4
$serverUrl = "http://${ip}:$($config.port)/"
$drive = Find-KindleDrive $KindleDrive
if ($drive) {
    $installed = Sync-Kindle $drive $serverUrl
    Write-Host "Kindle synchronized: $installed" -ForegroundColor Green
}
else {
    Write-Warning 'Kindle USB volume was not found. Connect it and run: .\Install.ps1 -KindleOnly'
}

Write-Host "PC monitor ready: ${serverUrl}health" -ForegroundColor Green
Write-Host 'Open KUAL -> PC Monitor -> Start Landscape Left/Right.' -ForegroundColor Green

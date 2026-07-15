param(
    [string]$IniPath
)

$ErrorActionPreference = 'Stop'

if (-not $IniPath) {
    $configPath = Join-Path $PSScriptRoot 'config.local.json'
    if (-not (Test-Path -LiteralPath $configPath)) {
        throw 'Specify -IniPath or run Install.ps1 first.'
    }
    $config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
    $IniPath = [string]$config.aida_ini
}

if (-not (Test-Path -LiteralPath $IniPath)) {
    throw "AIDA64 configuration not found: $IniPath"
}

$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$backupDirectory = Join-Path $workspace 'aida-backups'
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupPath = Join-Path $backupDirectory ("aida64-$stamp.ini")
Copy-Item -LiteralPath $IniPath -Destination $backupPath -Force

# AIDA64 stores this INI as UTF-16 LE with BOM.
$encoding = New-Object System.Text.UnicodeEncoding($false, $true)
$content = [System.IO.File]::ReadAllText($IniPath, $encoding)
$items = 'STIME SCPUCLK SCPUUTI SMEMUTI SUSEDMEM SDSK1READSPD SDSK1WRITESPD SGPU1CLK SGPU1UTI SGPU1USEDDEMEM SGPU1USEDDYMEM TCPUDIO TCPU TGPU1 TGPU1SOC PCPUPKG PCPU PGPU1'
$desired = [ordered]@{
    'LoadWithWindows'       = '0'
    'NoGUI'                 = '0'
    'AppStart'             = 'Normal'
    'HWMonUpdateFreqExtApp' = '2000'
    'HWMonEnableSharedMem'  = '0'
    'HWMonEnableRegistry'   = '1'
    'HWMonEnableWMI'        = '0'
    'HWMonEnableRTSS'       = '0'
    'HWMonExtAppItems'      = $items
    'LowLevelSMART'         = '0'
    'LowLevelRAIDEnum'      = '0'
    'LowLevelRAIDSMART'     = '0'
    'HWMonLogProcesses'     = '0'
}

foreach ($entry in $desired.GetEnumerator()) {
    $pattern = '(?m)^' + [regex]::Escape($entry.Key) + '=.*$'
    $matches = [regex]::Matches($content, $pattern)
    if ($matches.Count -ne 1) {
        throw "Expected exactly one $($entry.Key) entry, found $($matches.Count). Backup: $backupPath"
    }
    $replacement = $entry.Key + '=' + $entry.Value
    $content = [regex]::Replace($content, $pattern, $replacement)
}

[System.IO.File]::WriteAllText($IniPath, $content, $encoding)

$verified = [System.IO.File]::ReadAllText($IniPath, $encoding)
foreach ($entry in $desired.GetEnumerator()) {
    $expected = '(?m)^' + [regex]::Escape($entry.Key + '=' + $entry.Value) + '$'
    if (-not [regex]::IsMatch($verified, $expected)) {
        throw "Verification failed for $($entry.Key). Restore from: $backupPath"
    }
}

[pscustomobject]@{
    IniPath = $IniPath
    BackupPath = $backupPath
    RegistryUpdateMilliseconds = 2000
    ExportedSensorCount = $items.Split(' ').Count
}

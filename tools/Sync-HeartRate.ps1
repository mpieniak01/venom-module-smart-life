# Windows PowerShell 5.1. Import from one explicitly enrolled phone via USB or paired home Wi-Fi.
param([switch]$Enroll, [switch]$DryRun, [switch]$Automatic, [switch]$EnrollWifi, [switch]$WifiOnly,
      [string]$WifiEndpoint)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
$root = Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
[void][IO.Directory]::CreateDirectory($root)
$identity = Join-Path $root 'phone.sha256'
$status = Join-Path $root 'last.json'
function Get-Digest([string]$Text) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text))) }
    finally { $sha.Dispose() }
}
$homeFile = Join-Path $root 'wifi.sha256'
$addressFile = Join-Path $root 'wifi-endpoint'
$addressPattern = '^192\.168\.1\.\d{1,3}:[1-9]\d{4}$'
$transport = 'usb'
function Get-HomeDigest {
    $profile = Get-NetConnectionProfile -InterfaceAlias 'Wi-Fi' -ErrorAction SilentlyContinue |
        Where-Object NetworkCategory -eq 'Private' | Select-Object -First 1
    if (!$profile) { return }
    $ip = Get-NetIPAddress -InterfaceIndex $profile.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.PrefixLength -eq 24 -and $_.IPAddress -like '192.168.1.*' }
    if ($ip) { Get-Digest "$($profile.InstanceID)|$($profile.Name)" }
}
function Test-HomeWifi {
    (Test-Path $homeFile) -and ((Get-HomeDigest) -eq (Get-Content $homeFile -Raw))
}
function Find-WirelessPhone([string]$Expected) {
    if (!(Test-HomeWifi)) { return }
    $devices = @(& $adb devices)
    $endpoint = $null
    if ($WifiEndpoint) {
        if ($WifiEndpoint -notmatch $addressPattern) { throw 'Expected Android home Wi-Fi endpoint' }
        $endpoint = $WifiEndpoint
    } elseif (Test-Path $addressFile) {
        $saved = Get-Content $addressFile -Raw
        if ($saved -match $addressPattern) { $endpoint = $saved }
    }
    if ($endpoint -and ($devices -match ('^' + [regex]::Escape($endpoint) + '\s+device\s*$'))) {
        return $endpoint
    }
    if (!$WifiEndpoint -and (Test-Path "$root\Find-Phone.py") -and (Test-Path "$root\discovery\zeroconf")) {
        $local = Get-NetIPAddress -InterfaceAlias 'Wi-Fi' -AddressFamily IPv4 |
            Where-Object IPAddress -like '192.168.1.*' | Select-Object -First 1
        $candidates = @()
        $macFile = Join-Path $root 'wifi-peer.sha256'
        if (Test-Path $macFile) {
            $peer = Get-Content $macFile -Raw
            $candidates = @(Get-NetNeighbor -InterfaceAlias 'Wi-Fi' -AddressFamily IPv4 |
                Where-Object { $_.IPAddress -like '192.168.1.*' -and (Get-Digest $_.LinkLayerAddress) -eq $peer } |
                Select-Object -ExpandProperty IPAddress)
        }
        if ($endpoint) { $candidates += $endpoint.Split(':')[0] }
        $resolved = & py.exe -3 "$root\Find-Phone.py" $local.IPAddress @candidates
        if ($resolved -and $resolved -match $addressPattern) { $endpoint = $resolved }
    }
    $services = if (!$WifiEndpoint) { & $adb mdns services }
    foreach ($line in $services) {
        if ($line -notmatch '^adb-([a-zA-Z0-9]+)-[\w-]+\s+_adb-tls-connect\._tcp\.?\s+(192\.168\.1\.\d{1,3}:\d{1,5})\s*$') { continue }
        if ((Get-Digest $Matches[1]) -ne $Expected) { continue }
        $endpoint = $Matches[2]
        $service = ($line -split '\s+')[0] + '._adb-tls-connect._tcp'
        foreach ($device in $devices) {
            if ($device -match '^(\S+)\s+device\s*$' -and $Matches[1] -in @($service,$service.Replace('._adb','_adb'),$endpoint)) {
                return $Matches[1]
            }
        }
        break
    }
    if ($endpoint -and $endpoint -match $addressPattern) {
        $null = & $adb connect $endpoint
        if ($LASTEXITCODE -eq 0 -and (& $adb -s $endpoint get-state) -eq 'device') { return $endpoint }
    }
}
function Read-Phone([string]$Command) {
    $result = & $adb -s $target shell $Command
    if ($LASTEXITCODE -ne 0) { throw 'ADB read failed' }
    return $result
}
function Assert-Phone {
    if ($transport -eq 'wifi' -and !(Test-HomeWifi)) { throw 'Outside home Wi-Fi' }
    if ((Get-Digest (Read-Phone 'getprop ro.serialno')) -ne $expected) { throw 'Unrecognized phone' }
}
function Write-Status([string]$State, $Counts) {
    $report = [ordered]@{time=(Get-Date).ToString('o'); state=$State; transport=$transport; counts=$Counts}
    $json = $report | ConvertTo-Json -Compress -Depth 6
    $json | Set-Content -LiteralPath $status -Encoding UTF8
    $panel = '\\wsl.localhost\Ubuntu-Venom\home\ubuntu\venom\data\modules\dev\smart_home\heart-rate-status.json'
    [IO.File]::WriteAllText($panel, $json)
}
try {
    $expected = if (!$Enroll) { Get-Content -LiteralPath $identity -Raw }
    $target = $null
    if (!$WifiOnly) {
        $ErrorActionPreference = 'Continue'
        $serial = & $adb -d get-serialno 2>$null
        $ErrorActionPreference = 'Stop'
        if ($LASTEXITCODE -eq 0 -and $serial -and $serial -ne 'unknown') {
            $hash = Get-Digest $serial
            if ($Enroll) { $expected = $hash }
            if ($hash -eq $expected) { $target = $serial }
        }
    }
    if (!$target) {
        if ($Enroll -or $EnrollWifi) { throw 'Connect the intended USB phone' }
        $transport = 'wifi'
        $target = Find-WirelessPhone $expected
        if (!$target) {
            if ($Automatic -and !$DryRun) { Write-Status 'offline' $null; exit 0 }
            throw 'Enrolled phone unavailable'
        }
    }
    Assert-Phone
    if ((Read-Phone 'getprop ro.product.device') -ne 'degas') { throw 'Wrong model' }
    if ($Enroll) {
        if (Test-Path $identity) { throw 'Already enrolled' }
        $expected | Set-Content -LiteralPath $identity -Encoding ASCII -NoNewline
        return
    }
    if ($EnrollWifi) {
        $network = Get-HomeDigest
        if (!$network -or (Read-Phone 'ip route | grep wlan0') -notmatch '^192\.168\.1\.0/24 dev wlan0 ') {
            throw 'Expected private home Wi-Fi on both devices'
        }
        $network | Set-Content -LiteralPath $homeFile -Encoding ASCII -NoNewline
        return
    }
    $cli = @('-d','Ubuntu-Venom','-u','ubuntu','--cd','/home/ubuntu/venom','--exec',
        'env','ENV_FILE=.env.dev','PYTHONPATH=modules/venom-module-smart-life',
        '.venv/bin/python','-m','venom_module_smart_home.activity_usb','--transport',$transport)
    if ($DryRun) { $cli += '--dry-run' }
    $OutputEncoding = [Text.Encoding]::ASCII
    try {
        # Only send timezone and four system transitions. No app or content identifiers.
        $zone = Read-Phone 'getprop persist.sys.timezone'
        $screen = @(Read-Phone 'dumpsys usagestats | grep -oE ''time=.[0-9 :-]+. type=(SCREEN_INTERACTIVE|SCREEN_NON_INTERACTIVE|KEYGUARD_HIDDEN|KEYGUARD_SHOWN) ''')
        Assert-Phone
        if (!$zone -or !$screen.Count) { throw 'No screen data' }
        $screenResult = (@($zone) + $screen) | & wsl.exe @cli --screen
        if ($LASTEXITCODE -ne 0) { throw 'Screen import failed' }
    } catch { Write-Warning 'Screen activity unavailable' }
    $pilotState = 'error'
    try {
        $snapshot = & $adb -s $target exec-out content read --uri content://local.venom.healthpilot.sync.bridge/snapshot
        if ($LASTEXITCODE -ne 0 -or !$snapshot) { throw 'Pilot unavailable' }
        Assert-Phone
        $resultPilot = $snapshot | & wsl.exe @cli --pilot
        if ($LASTEXITCODE -ne 0) { throw 'Pilot import failed' }
        $summary = @($resultPilot)[-1] | ConvertFrom-Json
        $pilotState = if ($summary.errors) { 'partial' } else { 'ok' }
    } catch { Write-Warning 'Health Pilot read failed' }
    $inboxState = 'idle'
    if (!$DryRun -and (Test-Path '\\wsl.localhost\Ubuntu-Venom\home\ubuntu\venom\data\modules\dev\smart_home\xiaomi-inbox\*hlth_center*.csv')) {
        try {
            $inboxResult = & wsl.exe @cli --inbox
            if ($LASTEXITCODE -ne 0) { throw 'Archive import failed' }
            $inboxState = 'ok'
        } catch { $inboxState = 'error' }
    }
    $version = Read-Phone 'dumpsys package com.xiaomi.wearable | grep versionName | head -1'
    if ($version -notmatch 'versionName=3\.60\.0i\s*$') { throw 'Unsupported Mi Fitness version' }
    $dir = '/sdcard/Android/data/com.xiaomi.wearable/files/log'
    $stamp = Get-Digest ($transport + ((Read-Phone "cd $dir && stat -c '%s %Y' XiaomiFit.main.log*") -join ','))
    $cache = Join-Path $root 'last-stamp'
    if ($Automatic -and !$WifiOnly -and (Test-Path $cache) -and (Get-Content $cache -Raw) -eq $stamp -and
        (Get-Item $cache).LastWriteTime -gt (Get-Date).AddMinutes(-30)) { exit 0 }
    $payload = @(Read-Phone ("cd $dir && " + 'grep -hoE ''(Calories|Step|Hr|RestHr|Stress|Spo2|SleepState|TrainingLoad|Weight|Temperature|ValidStand)Item\([^()]*\)'' XiaomiFit.main.log* | sort -u'))
    if (!$payload.Count) { throw 'No Mi Fitness records' }
    Assert-Phone
    $cli += '--all-metrics'
    $result = $payload | & wsl.exe @cli
    if ($LASTEXITCODE -ne 0) { throw 'Smart Life import failed' }
    $counts = @($result)[-1] | ConvertFrom-Json
    $counts | Add-Member -NotePropertyName pilot -NotePropertyValue $pilotState
    $counts | Add-Member -NotePropertyName inbox -NotePropertyValue $inboxState
    if (!$DryRun) {
        if ($transport -eq 'wifi' -and $target -match $addressPattern) {
            $mac = Get-NetNeighbor -InterfaceAlias 'Wi-Fi' -IPAddress ($target.Split(':')[0]) -ErrorAction SilentlyContinue |
                Select-Object -First 1 -ExpandProperty LinkLayerAddress
            if ($mac -and $mac -ne '00-00-00-00-00-00') {
                Get-Digest $mac | Set-Content -LiteralPath "$root\wifi-peer.sha256" -Encoding ASCII -NoNewline
            }
            $target | Set-Content -LiteralPath $addressFile -Encoding ASCII -NoNewline
        }
        Write-Status 'ok' $counts
        $stamp | Set-Content -LiteralPath $cache -Encoding ASCII -NoNewline
    }
    $counts | ConvertTo-Json -Compress -Depth 6
} catch {
    if (!$DryRun -and !$EnrollWifi -and !$Enroll) { Write-Status 'error' $null }
    throw
}

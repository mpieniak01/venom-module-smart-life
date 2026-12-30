# Windows PowerShell 5.1. Import from one explicitly enrolled phone via USB or paired home Wi-Fi.
param([switch]$Collect, [switch]$Enroll, [switch]$EnrollWifi, [switch]$WifiOnly,
      [string]$WifiEndpoint)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (!$Enroll -and !$EnrollWifi -and (!$Collect -or ![Console]::IsOutputRedirected)) { throw "Use the Smart Life scheduler" }
$adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
$root = Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
[void][IO.Directory]::CreateDirectory($root)
$identity = Join-Path $root 'phone.sha256'
$WarningPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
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
    if (!(Test-HomeWifi)) { exit 11 }
    $target = Find-WirelessPhone $expected
    if (!$target) {
        exit 10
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
$data = [ordered]@{screen=$null; pilot=$null; phone=$null; movement=$null}
$lf = [char]10
try {
    # Only send timezone and four system transitions. No app or content identifiers.
    $zone = Read-Phone 'getprop persist.sys.timezone'
    $screen = @(Read-Phone 'dumpsys usagestats | grep -oE ''time=.[0-9 :-]+. type=(SCREEN_INTERACTIVE|SCREEN_NON_INTERACTIVE|KEYGUARD_HIDDEN|KEYGUARD_SHOWN) ''')
    Assert-Phone
    if (!$zone -or !$screen.Count) { throw 'No screen data' }
    $data.screen = (@($zone) + $screen) -join $lf
} catch { $data.screen = $null }
try {
    $snapshot = & $adb -s $target exec-out content read --uri content://local.venom.healthpilot.sync.bridge/snapshot
    if ($LASTEXITCODE -ne 0 -or !$snapshot) { throw 'Pilot unavailable' }
    Assert-Phone
    $data.pilot = $snapshot -join $lf
} catch { $data.pilot = $null }
try {
    $version = Read-Phone 'dumpsys package com.xiaomi.wearable | grep versionName | head -1'
    if ($version -notmatch 'versionName=3\.60\.0i\s*$') { throw 'Unsupported Mi Fitness version' }
    $dir = '/sdcard/Android/data/com.xiaomi.wearable/files/log'
    $payload = @(Read-Phone ("cd $dir && " + 'grep -hoE ''(Calories|Step|Hr|RestHr|Stress|Spo2|SleepState|TrainingLoad|Weight|Temperature|ValidStand)Item\([^()]*\)'' XiaomiFit.main.log* | sort -u'))
    if (!$payload.Count) { throw 'No Mi Fitness records' }
    Assert-Phone
    $data.phone = $payload -join $lf
} catch { $data.phone = $null }
try {
    if ($version -notmatch 'versionName=3\.60\.0i\s*$') { throw 'Unsupported Mi Fitness version' }
    # The home report is the app's merged daily total, including distance.
    $movement = @(Read-Phone ("cd $dir && " + 'grep -hoE ''^[0-9-]+ [0-9:.]+\|3\.60\.0i\|I\|fitness_[0-9_]+\|\[HomeDataRepository\] STEP - \(DailyStepReport\(time=[0-9]+, time = [0-9 :\-]+, tag=.home., steps=[0-9]+, distance=[0-9]+(, calories=[^[]*stepRecords=\[[^]]*\])?'' XiaomiFit.main.log* | sed -E ''s/, calories=[^[]*stepRecords=/, stepRecords=/'' | sort -u'))
    Assert-Phone
    if ($movement.Count) { $data.movement = $movement -join $lf }
} catch { $data.movement = $null }
Assert-Phone
if ($transport -eq 'wifi' -and $target -match $addressPattern) {
    $mac = Get-NetNeighbor -InterfaceAlias 'Wi-Fi' -IPAddress ($target.Split(':')[0]) -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty LinkLayerAddress
    if ($mac -and $mac -ne '00-00-00-00-00-00') {
        Get-Digest $mac | Set-Content -LiteralPath "$root\wifi-peer.sha256" -Encoding ASCII -NoNewline
    }
    $target | Set-Content -LiteralPath $addressFile -Encoding ASCII -NoNewline
}
$data | ConvertTo-Json -Compress -Depth 3
exit 0

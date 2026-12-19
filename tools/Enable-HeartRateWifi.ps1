# Windows PowerShell, after phone and home network enrollment.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
$name = 'Venom-SmartLife-HeartRate-WiFi'
$legacy = 'Venom-SmartLife-HeartRate-USB'
foreach ($file in 'phone.sha256','wifi.sha256') {
    if (!(Test-Path (Join-Path $root $file))) { throw "Missing $file" }
}
if (!(Test-Path "$root\discovery\zeroconf")) {
    & py.exe -3 -m pip install --target "$root\discovery" --only-binary=:all: zeroconf==0.154.1
    if ($LASTEXITCODE) { throw 'Discovery setup failed' }
}
foreach ($file in 'Find-Phone.py','Sync-HeartRate.ps1') {
    Copy-Item (Join-Path $PSScriptRoot $file) -Destination $root -Force
}
# Retire old timers. Only the running Smart Life API can request a read.
foreach ($task in $name,$legacy) {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Disable-ScheduledTask -TaskName $task | Out-Null
    }
}

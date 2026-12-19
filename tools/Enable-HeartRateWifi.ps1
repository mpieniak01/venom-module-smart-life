# Windows PowerShell, after phone and home network enrollment.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
$ps = Join-Path $root 'Sync-HeartRate.ps1'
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
& powershell.exe -NoProfile -File $ps -WifiOnly -DryRun
if ($LASTEXITCODE) { throw 'Wi-Fi validation failed' }
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $ps + '" -Automatic -WifiOnly')
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(15) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Smart Life: tetno przez domowe Wi-Fi co 15 minut' -Force | Out-Null
if (Get-ScheduledTask -TaskName $legacy -ErrorAction SilentlyContinue) {
    Disable-ScheduledTask -TaskName $legacy | Out-Null
}
Start-ScheduledTask -TaskName $name

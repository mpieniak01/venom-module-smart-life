# Run in Windows PowerShell as the signed-in user with only the intended USB phone attached.
$root=Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
$ps=Join-Path $root 'Sync-HeartRate.ps1';
[void][IO.Directory]::CreateDirectory($root)
$ErrorActionPreference='Stop'
if (Get-ScheduledTask -TaskName 'Venom-SmartLife-HeartRate-USB' -ErrorAction SilentlyContinue) {
    throw 'Task already installed'
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Sync-HeartRate.ps1') -Destination $ps
if (!(Test-Path (Join-Path $root 'phone.sha256'))) {
    & powershell.exe -NoProfile -File $ps -Enroll
    if ($LASTEXITCODE) { throw 'Enrollment failed' }
}
& powershell.exe -NoProfile -File $ps -DryRun
if ($LASTEXITCODE) { throw 'Validation failed' }
$name='Venom-SmartLife-HeartRate-USB'
$ErrorActionPreference='Stop'
$action=New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "'+$ps+'" -Automatic')
$trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
$principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Smart Life: odczyt tetna z przypisanego Xiaomi po USB lub domowym Wi-Fi, gdy uzytkownik jest zalogowany.' | Select-Object TaskName,State
Start-ScheduledTask -TaskName $name

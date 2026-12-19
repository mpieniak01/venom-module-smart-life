# Enroll a single USB phone. No Windows task or background service.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB'
[void][IO.Directory]::CreateDirectory($root)
$ps = Join-Path $root 'Sync-HeartRate.ps1'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Sync-HeartRate.ps1') -Destination $ps
if (!(Test-Path (Join-Path $root 'phone.sha256'))) {
    & powershell.exe -NoProfile -File $ps -Enroll
    if ($LASTEXITCODE) { throw 'Enrollment failed' }
}

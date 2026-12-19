$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$jdk=$env:JAVA_HOME
if(!$jdk -or !(Test-Path "$jdk\bin\javac.exe")){throw "Set JAVA_HOME to JDK 17."}
if($env:ANDROID_HOME){$sdk=$env:ANDROID_HOME}else{$sdk="$env:LOCALAPPDATA\Android\Sdk"}
$bt="$sdk\build-tools\35.0.1"
$jar="$sdk\platforms\android-35\android.jar"
function Invoke-BuildTool($tool){ & $tool @args; if($LASTEXITCODE){throw "Build failed at $tool"} }
$out=Join-Path $PSScriptRoot ("build-"+[guid]::NewGuid())
New-Item -ItemType Directory $out | Out-Null
Invoke-BuildTool "$jdk\bin\javac.exe" -encoding UTF-8 -source 8 -target 8 -bootclasspath "$jar;$bt\core-lambda-stubs.jar" -d $out Pilot.java
Invoke-BuildTool "$jdk\bin\jar.exe" cf "$out\code.jar" -C $out local
Invoke-BuildTool "$jdk\bin\java.exe" -cp "$bt\lib\d8.jar" com.android.tools.r8.D8 --min-api 34 --lib $jar --output $out "$out\code.jar"
Invoke-BuildTool "$bt\aapt.exe" package -f -M AndroidManifest.xml -I $jar -F "$out\raw.apk"
Push-Location $out
try {Invoke-BuildTool "$bt\aapt.exe" add raw.apk classes.dex} finally {Pop-Location}
Invoke-BuildTool "$bt\zipalign.exe" -f 4 "$out\raw.apk" "$out\aligned.apk"
Invoke-BuildTool "$jdk\bin\java.exe" -jar "$bt\lib\apksigner.jar" sign --ks "$HOME\.android\debug.keystore" --ks-pass pass:android --out Pilot.apk "$out\aligned.apk"
Invoke-BuildTool "$jdk\bin\java.exe" -jar "$bt\lib\apksigner.jar" verify Pilot.apk

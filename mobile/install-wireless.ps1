<#
.SYNOPSIS
Installs and launches mobile\VAVE.apk on an Android phone over ADB (USB or Wireless Debugging).
#>
param(
    [string]$Address = "",
    [string]$Pair = "",
    [string]$Code = "",
    [string]$ApkPath = "$PSScriptRoot\VAVE.apk"
)

$ErrorActionPreference = "Stop"

$Adb = "E:\Android\Sdk\platform-tools\adb.exe"
if (-not (Test-Path $Adb)) {
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "adb.exe not found. Install Android SDK platform-tools on E:." }
    $Adb = $cmd.Source
}

if (-not (Test-Path $ApkPath)) {
    throw "APK not found at $ApkPath. Run .\build-apk.ps1 first."
}

$env:ADB_MDNS_AUTO_CONNECT = "adb-tls-connect"
& $Adb start-server | Out-Null

if ($Pair) {
    if (-not $Code) {
        throw "Provide -Code <6-digit-pairing-code> when using -Pair <ip:port>."
    }
    Write-Host "Pairing with $Pair..." -ForegroundColor Yellow
    & $Adb pair $Pair $Code
    if ($LASTEXITCODE -ne 0) { throw "ADB pairing failed." }
}

if ($Address) {
    Write-Host "Connecting to $Address..." -ForegroundColor Yellow
    & $Adb connect $Address
    if ($LASTEXITCODE -ne 0) { throw "ADB connect failed." }
} else {
    Start-Sleep -Seconds 2
}

$lines = (& $Adb devices) | Where-Object { $_ -match "\tdevice$" }
if (-not $lines) {
    Write-Host "Currently discovered mDNS services:" -ForegroundColor DarkGray
    & $Adb mdns services
    throw "No authorized ADB device connected. Pass -Address <ip:port> (or -Pair <ip:pairPort> -Code <code> -Address <ip:port>)."
}

$serial = ($lines | Select-Object -First 1) -split "\t" | Select-Object -First 1
Write-Host "Installing $ApkPath onto $serial..." -ForegroundColor Cyan
& $Adb -s $serial install -r -d $ApkPath
if ($LASTEXITCODE -ne 0) { throw "APK install failed." }

Write-Host "Launching ALINA on $serial..." -ForegroundColor Green
& $Adb -s $serial shell monkey -p com.vave.app -c android.intent.category.LAUNCHER 1

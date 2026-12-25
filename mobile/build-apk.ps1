# Builds a standalone ALINA APK on Windows (keeping SDK/Gradle/C++/npm caches off C:
# and routing CMake .cxx staging directories to a short path to avoid Windows MAX_PATH limits).
param(
    [string]$Architectures = "arm64-v8a"
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " Building ALINA Standalone Android APK     " -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

$MobileDir = $PSScriptRoot

if (-not $env:JAVA_HOME -and (Test-Path "D:\Android\Android Studio\jbr")) {
    $env:JAVA_HOME = "D:\Android\Android Studio\jbr"
}
if (-not $env:ANDROID_HOME -and (Test-Path "E:\Android\Sdk")) {
    $env:ANDROID_HOME = "E:\Android\Sdk"
}
if (-not $env:GRADLE_USER_HOME) {
    $env:GRADLE_USER_HOME = if (Test-Path "F:\sohail\DevCaches") { "F:\sohail\DevCaches\.gradle" } else { "$MobileDir\.gradle" }
}
if (-not $env:npm_config_cache -and (Test-Path "E:\programs\.npm-cache")) {
    $env:npm_config_cache = "E:\programs\.npm-cache"
}

$CxxStagingRoot = if (Test-Path "F:\sohail\DevCaches") { "F:/sohail/DevCaches/cxx" } else { ($MobileDir -replace '\\', '/') + "/.cxx" }
$InitScriptPath = Join-Path $env:GRADLE_USER_HOME "vave-short-cxx.init.gradle"
New-Item -ItemType Directory -Force -Path $env:GRADLE_USER_HOME | Out-Null
$InitScriptContent = @"
allprojects { proj ->
    def applyShortCxx = {
        def androidExt = proj.extensions.findByName("android")
        if (androidExt != null && androidExt.hasProperty("externalNativeBuild")) {
            def dirName = proj.name.replaceAll(/[^A-Za-z0-9._-]/, "_")
            androidExt.externalNativeBuild.cmake.buildStagingDirectory = new File("$CxxStagingRoot/`${dirName}")
        }
    }
    proj.plugins.withId("com.android.application") { applyShortCxx() }
    proj.plugins.withId("com.android.library") { applyShortCxx() }
    proj.afterEvaluate { applyShortCxx() }
}
"@
[System.IO.File]::WriteAllText($InitScriptPath, $InitScriptContent, [System.Text.UTF8Encoding]::new($false))

Set-Location $MobileDir

Write-Host "`n1. Running Expo Prebuild..." -ForegroundColor Yellow
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& npx expo prebuild --platform android --no-install
$prebuildCode = $LASTEXITCODE
$ErrorActionPreference = $prevPref
if ($prebuildCode -ne 0) {
    throw "Expo prebuild failed with exit code $prebuildCode"
}

# Remove any leftover in-tree .cxx folders that used long paths
Get-ChildItem "$MobileDir\node_modules", "$MobileDir\android" -Directory -Recurse -Filter ".cxx" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch 'build\\intermediates' } |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "`n2. Compiling Standalone Android APK ($Architectures) via Gradle..." -ForegroundColor Yellow
Set-Location "$MobileDir\android"
$gradleArgs = @("--init-script", $InitScriptPath, "assembleRelease", "--no-daemon")
if ($Architectures) {
    $gradleArgs += "-PreactNativeArchitectures=$Architectures"
}
$ErrorActionPreference = "Continue"
& .\gradlew.bat @gradleArgs
$gradleCode = $LASTEXITCODE
$ErrorActionPreference = $prevPref
if ($gradleCode -ne 0) {
    throw "Gradle build failed with exit code $gradleCode"
}

$BuiltApk = "$MobileDir\android\app\build\outputs\apk\release\app-release.apk"
$VaveApk = "$MobileDir\VAVE.apk"

if (Test-Path $BuiltApk) {
    Copy-Item -Path $BuiltApk -Destination $VaveApk -Force
    Write-Host "`n==========================================" -ForegroundColor Green
    Write-Host " SUCCESS! Standalone APK built." -ForegroundColor Green
    Write-Host " APK: $VaveApk" -ForegroundColor Green
    Write-Host "==========================================" -ForegroundColor Green
} else {
    throw "Build finished but no APK at $BuiltApk"
}

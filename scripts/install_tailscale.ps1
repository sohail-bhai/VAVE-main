<#
.SYNOPSIS
Installs Tailscale into E:\programs\Tailscale (avoiding the C: drive) and starts login.
#>
param(
    [string]$InstallDir = "E:\programs\Tailscale\",
    [string]$MsiPath = "E:\programs\Tailscale\installer\tailscale-setup-1.106.4-amd64.msi",
    [string]$ExpectedSha256 = "9686848637e3f499532ef714bfe30709b15515f2b9a7173da95cc0ca549ac3ad"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $MsiPath)) {
    throw "Tailscale installer not found at $MsiPath"
}

$actualHash = (Get-FileHash $MsiPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualHash -ne $ExpectedSha256.ToLowerInvariant()) {
    throw "SHA256 mismatch for $MsiPath ($actualHash != $ExpectedSha256)"
}

$exe = Join-Path $InstallDir "tailscale.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Installing Tailscale into $InstallDir (Windows UAC approval required)..."
    $args = "/i `"$MsiPath`" INSTALLDIR=`"$InstallDir`" /qb! /l*v `"E:\programs\Tailscale\install.log`""
    $proc = Start-Process -FilePath "msiexec.exe" -ArgumentList $args -Verb RunAs -Wait -PassThru
    if ($proc.ExitCode -ne 0) {
        throw "msiexec failed with exit code $($proc.ExitCode). Inspect E:\programs\Tailscale\install.log"
    }
}

if (-not (Test-Path $exe)) {
    $cmd = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($cmd) { $exe = $cmd.Source }
}

if (-not (Test-Path $exe)) {
    throw "tailscale.exe not found after installation."
}

Write-Host "Tailscale installed: $exe"
Write-Host "Starting Tailscale sign-in (open the URL shown if not already signed in)..."
& $exe up
& $exe status

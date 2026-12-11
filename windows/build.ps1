# Build, sign and zip the Verse Quartermaster exe. Needs Python 3.12+ (winget install
# Python.Python.3.13); the build tools are pinned and installed into a venv under build\.
#
#   powershell -ExecutionPolicy Bypass -File windows\build.ps1 [-SigningDir DIR]
#
# Signs with a self-signed code-signing key: codesign.pem + codesign.key from
# -SigningDir (default: the SC_LOADOUT_SIGNING environment variable, else
# %USERPROFILE%\sc-loadout-signing), never kept in this repo. Without them the exe is
# built unsigned, with a warning.
# Output: windows\dist\VerseQuartermaster.exe and -windows.zip

param([string]$SigningDir = $(if ($env:SC_LOADOUT_SIGNING) { $env:SC_LOADOUT_SIGNING } else { Join-Path $env:USERPROFILE "sc-loadout-signing" }))
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$name = "VerseQuartermaster"

# The real Python, not the Microsoft Store placeholder in WindowsApps
$python = Get-Command python.exe -All -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -notlike "*\WindowsApps\*" } | Select-Object -First 1 -ExpandProperty Source
if (-not $python) {
    $python = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $python) { throw "Python 3.12+ isn't installed. Run: winget install Python.Python.3.13" }

# Pinned build tools. The app's window is a page shown by Edge (or Chrome) from a small server built
# into the exe, all standard library; only the game companion's screen reading (mining and salvage
# scans, the CrimeStat badge) needs numpy, Pillow and the Windows OCR bindings
$venv = Join-Path $PSScriptRoot "build\venv"
$vpy = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $vpy)) { & $python -m venv $venv; if ($LASTEXITCODE) { throw "Creating the venv failed" } }
& $vpy -m pip install --quiet --disable-pip-version-check pyinstaller==6.11.1 numpy==2.5.5 pillow==13.0.0 zstandard==0.26.0 `
    winrt-runtime==4.2.1 "winrt-Windows.Foundation==4!10.0.28000.2957" "winrt-Windows.Foundation.Collections==4!10.0.28000.2957" `
    "winrt-Windows.Globalization==4!10.0.28000.2957" "winrt-Windows.Graphics.Imaging==4!10.0.28000.2957" `
    "winrt-Windows.Media.Ocr==4!10.0.28000.2957" "winrt-Windows.Storage.Streams==4!10.0.28000.2957"
if ($LASTEXITCODE) { throw "Installing the build tools failed" }

$work = Join-Path $PSScriptRoot "build\work"
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $work | Out-Null
Copy-Item ..\src\*.py, ..\src\icon.png, ..\src\signatures.json, icon.ico, version.txt $work
Copy-Item -Recurse ..\src\web (Join-Path $work "web")
Push-Location $work
try {
    # PyInstaller logs to stderr, which Windows PowerShell turns into errors under "Stop"
    $ErrorActionPreference = "Continue"
    & $vpy -m PyInstaller --noconfirm --onefile --windowed --name $name --icon icon.ico `
        --version-file version.txt --add-data "icon.png;." --add-data "signatures.json;." --add-data "web;web" `
        --hidden-import __future__ --collect-submodules winrt --collect-submodules numpy `
        --hidden-import scan_overlay --hidden-import zstandard --hidden-import discord_presence --hidden-import signalrgb_alert --hidden-import openrgb_alert --hidden-import virpil_leds --hidden-import virpil_hid_win `
        --exclude-module PySide6 quartermaster.py *> pyinstaller.log
    $ErrorActionPreference = "Stop"
    if ($LASTEXITCODE) { throw "PyInstaller failed, see $work\pyinstaller.log" }
} finally { Pop-Location }

$dist = Join-Path $PSScriptRoot "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
$exe = Join-Path $dist "$name.exe"
Copy-Item (Join-Path $work "dist\$name.exe") $exe -Force

# Sign with the existing key. Windows can't read the PEM files, so they're packed into
# a throwaway PFX with Git's openssl first
$pem, $key = (Join-Path $SigningDir "codesign.pem"), (Join-Path $SigningDir "codesign.key")
$signed = $false
if ((Test-Path $pem) -and (Test-Path $key)) {
    $openssl = Get-Command openssl.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
    if (-not $openssl) { $openssl = "${env:ProgramFiles}\Git\usr\bin\openssl.exe" }
    if (-not (Test-Path $openssl)) { throw "openssl not found (it comes with Git for Windows)" }
    $pfx = Join-Path $work "codesign.pfx"
    $pass = [Guid]::NewGuid().ToString("N")
    & $openssl pkcs12 -export -in $pem -inkey $key -out $pfx -passout "pass:$pass"
    if ($LASTEXITCODE) { throw "Packing the signing key failed" }
    try {
        $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 $pfx, $pass
        $sig = Set-AuthenticodeSignature $exe -Certificate $cert -HashAlgorithm SHA256 `
            -TimestampServer "http://timestamp.digicert.com"
        # A self-signed certificate that isn't trusted on this PC reports UnknownError,
        # but the signature itself is valid: check it's ours and timestamped
        if (-not $sig.SignerCertificate -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint -or -not $sig.TimeStamperCertificate) {
            throw "Signing failed: $($sig.StatusMessage)"
        }
        Write-Host "Signed by $($cert.Subject) ($($cert.Thumbprint)), timestamped."
        $signed = $true
    } finally { Remove-Item $pfx -ErrorAction SilentlyContinue }
} else {
    Write-Warning "No signing key in $SigningDir (codesign.pem + codesign.key): the exe is unsigned."
}

$pkg = Join-Path $work "pkg"
New-Item -ItemType Directory -Force $pkg | Out-Null
Copy-Item $exe, Create-Shortcut.ps1 $pkg
if ($signed) {
    # The public certificate and its installer, so Windows can show a known publisher
    Copy-Item StarCitizenShipLoadoutPlanner.cer, Install-Certificate.ps1, Install-Certificate.bat $pkg
}
Copy-Item README-windows.txt (Join-Path $pkg "README.txt")
$zip = Join-Path $dist "$name-windows.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $pkg "*") -DestinationPath $zip -CompressionLevel Optimal
Remove-Item -Recurse -Force $work
Write-Host "Built: windows\dist\$name.exe and windows\dist\$name-windows.zip"

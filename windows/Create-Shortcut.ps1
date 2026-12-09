# Put a "Verse Quartermaster" shortcut on your desktop, pointing at the exe next to
# this script (or windows\dist\ when run from the repo).
#
#   powershell -ExecutionPolicy Bypass -File windows\Create-Shortcut.ps1
$ErrorActionPreference = "Stop"
$exe = @((Join-Path $PSScriptRoot "VerseQuartermaster.exe"), (Join-Path $PSScriptRoot "dist\VerseQuartermaster.exe")) |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) { throw "VerseQuartermaster.exe not found next to this script or in dist\: build it first" }
# The real desktop folder, which OneDrive may have moved
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Verse Quartermaster.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = (Resolve-Path $exe).Path
$s.WorkingDirectory = Split-Path $s.TargetPath
$s.IconLocation = "$($s.TargetPath),0"
$s.Description = "Trading, ship loadouts and crafting for Star Citizen"
$s.Save()
Write-Host "Shortcut: $lnk -> $($s.TargetPath)"

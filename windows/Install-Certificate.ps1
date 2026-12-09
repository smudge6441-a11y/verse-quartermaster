# Trusts the Star Citizen Ship Loadout Planner signing certificate for YOUR Windows
# user only (no admin needed), so the exe shows a known publisher instead of
# "Unknown publisher". Windows asks you to confirm adding it to Trusted Root.
#
# Undo later: run  certmgr.msc  ->  Trusted Root Certification Authorities and
# Trusted Publishers -> Certificates -> delete "Star Citizen Ship Loadout Planner".
$ErrorActionPreference = "Stop"
$cer = Join-Path $PSScriptRoot "StarCitizenShipLoadoutPlanner.cer"
$expected = "59B37296E547363FD903FD23CE969B5E0CDC76F7"
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 $cer
if ($cert.Thumbprint -ne $expected) {
    Write-Host "Certificate thumbprint doesn't match ($($cert.Thumbprint)). Not installing." -ForegroundColor Red
    exit 1
}
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\CurrentUser\TrustedPublisher | Out-Null
Write-Host "Installed. StarCitizenShipLoadoutPlanner.exe now shows a verified publisher." -ForegroundColor Green

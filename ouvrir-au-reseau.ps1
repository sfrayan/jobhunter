<#
Ouvre Job Hunter aux autres appareils de la maison (un portable, une tablette…).
Clic droit > « Exécuter avec PowerShell », puis accepter la demande de Windows.

Ce que ça fait :
  1. ajoute JOBHUNTER_HOTE=0.0.0.0 dans %USERPROFILE%\.jobhunter\reglages.env ;
  2. ouvre le port de Job Hunter dans le pare-feu, pour le réseau local seulement (jamais Internet).
Chaque nouvel appareil devra taper votre PIN une fois. Puis relancez Job Hunter.

Pour revenir en arrière :  .\ouvrir-au-reseau.ps1 -Fermer
#>
param([switch]$Fermer, [string]$Reglages = "")
$nom = "Job Hunter (réseau local)"
if (-not $Reglages) { $Reglages = Join-Path $env:USERPROFILE ".jobhunter\reglages.env" }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  $suite = if ($Fermer) { " -Fermer" } else { "" }
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Reglages `"$Reglages`"$suite"
  exit
}

$lignes = if (Test-Path $Reglages) { @(Get-Content $Reglages -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*JOBHUNTER_HOTE\s*=' }) } else { @() }
$port = ($lignes | Where-Object { $_ -match '^\s*JOBHUNTER_PORT\s*=\s*(\d+)' } | ForEach-Object { $Matches[1] }) | Select-Object -First 1
if (-not $port) { $port = 8000 }
Get-NetFirewallRule -DisplayName $nom -ErrorAction SilentlyContinue | Remove-NetFirewallRule

if ($Fermer) {
  Set-Content $Reglages $lignes -Encoding UTF8
  Write-Host "Fait : Job Hunter n'écoute plus que ce PC (après l'avoir relancé)." -ForegroundColor Green
} else {
  New-Item -ItemType Directory -Force (Split-Path $Reglages) | Out-Null
  Set-Content $Reglages ($lignes + "JOBHUNTER_HOTE=0.0.0.0") -Encoding UTF8
  New-NetFirewallRule -DisplayName $nom -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port `
    -RemoteAddress LocalSubnet -Profile Any -Description "Job Hunter depuis les appareils de la maison (réseau local seulement)." | Out-Null
  $ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -in 'Dhcp', 'Manual' -and $_.IPAddress -notlike '169.*' } | Select-Object -First 1).IPAddress
  Write-Host "Fait. Relancez Job Hunter, puis ouvrez depuis l'autre appareil : http://${ip}:$port" -ForegroundColor Green
}
Start-Sleep 10

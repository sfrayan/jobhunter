<#
Installe Job Hunter sur ce PC : uv (Python), Ollama (l'IA locale), un modèle d'IA et l'environnement Python.
Relançable sans risque : ce qui est déjà là est gardé.

  .\installer.ps1                       questions guidées
  .\installer.ps1 -Modele qwen3.5:9b    choisir le modèle soi-même
  .\installer.ps1 -SansQuestion         tout par défaut, sans rien demander
  .\installer.ps1 -SansRaccourci        sans raccourci sur le bureau
#>
param(
  [string]$Modele = "",
  [switch]$SansQuestion,
  [switch]$SansRaccourci
)
$ErrorActionPreference = "Stop"
$Projet = $PSScriptRoot
$Maison = Join-Path $env:USERPROFILE ".jobhunter"
$Reglages = Join-Path $Maison "reglages.env"
$Ollama = "http://127.0.0.1:11434"

function Write-Etape($texte) { Write-Host ""; Write-Host "== $texte" -ForegroundColor Cyan }
function Write-Ok($texte) { Write-Host "   $texte" -ForegroundColor Green }
function Write-Attention($texte) { Write-Host "   $texte" -ForegroundColor Yellow }
function Stop-Installation($texte) {
  Write-Host ""; Write-Host $texte -ForegroundColor Red
  if (-not $SansQuestion) { Read-Host "Entrée pour fermer" | Out-Null }
  exit 1
}
function Read-Choix($question, $defaut) {
  if ($SansQuestion) { return $defaut }
  $r = Read-Host "$question [$defaut]"
  if ($r) { return $r.Trim() } else { return $defaut }
}
function Update-Chemin {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Find-Programme($nom, $chemins) {
  $c = Get-Command $nom -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in $chemins) { if (Test-Path $p) { return $p } }
  return $null
}
function Install-Winget($id, $nom) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Stop-Installation "winget est introuvable. Installez « App Installer » depuis le Microsoft Store, ou installez $nom à la main, puis relancez."
  }
  Write-Host "   Installation de $nom avec winget..."
  & winget install --id $id -e --accept-source-agreements --accept-package-agreements
  if ($LASTEXITCODE -ne 0) { Stop-Installation "L'installation de $nom a échoué (code $LASTEXITCODE)." }
  Update-Chemin
}
function Get-Modeles {
  try { return @((Invoke-RestMethod "$Ollama/api/tags" -TimeoutSec 3).models | ForEach-Object { $_.name }) } catch { return $null }
}

Write-Host "Job Hunter : installation sur ce PC" -ForegroundColor White
Write-Host "Dossier du projet : $Projet"

# --- 1. Windows et Edge ---------------------------------------------------------------------------------------
Write-Etape "Vérification de Windows et d'Edge"
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ }
if ($edge) { Write-Ok "Microsoft Edge présent." } else { Write-Attention "Edge introuvable : la lecture des annonces et l'envoi sur les sites ne marcheront pas sans lui." }

# --- 2. uv --------------------------------------------------------------------------------------------------
Write-Etape "uv (gestionnaire Python)"
$cheminsUv = @("$env:USERPROFILE\.local\bin\uv.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe")
$uv = Find-Programme "uv" $cheminsUv
if (-not $uv) { Install-Winget "astral-sh.uv" "uv"; $uv = Find-Programme "uv" $cheminsUv }
if (-not $uv) { Stop-Installation "uv est installé mais introuvable : fermez cette fenêtre, ouvrez-en une nouvelle et relancez." }
Write-Ok "uv : $uv"

# --- 3. Ollama ----------------------------------------------------------------------------------------------
Write-Etape "Ollama (l'IA locale)"
$cheminsOllama = @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")
$ollamaExe = Find-Programme "ollama" $cheminsOllama
if (-not $ollamaExe) { Install-Winget "Ollama.Ollama" "Ollama"; $ollamaExe = Find-Programme "ollama" $cheminsOllama }
if (-not $ollamaExe) { Stop-Installation "Ollama est installé mais introuvable : fermez cette fenêtre, ouvrez-en une nouvelle et relancez." }
Write-Ok "Ollama : $ollamaExe"
$installes = Get-Modeles
if ($null -eq $installes) {
  Write-Host "   Démarrage d'Ollama..."
  Start-Process $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
  for ($i = 0; $i -lt 30 -and $null -eq $installes; $i++) { Start-Sleep -Seconds 1; $installes = Get-Modeles }
  if ($null -eq $installes) { Stop-Installation "Ollama ne répond pas sur $Ollama. Lancez l'application Ollama, puis relancez l'installation." }
}
Write-Ok "Ollama répond."

# --- 4. Le modèle d'IA ----------------------------------------------------------------------------------------
Write-Etape "Choix du modèle d'IA"
$vram = 0
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
  try { $vram = [math]::Round([int]((& nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | Select-Object -First 1).Trim()) / 1024) } catch { $vram = 0 }
}
if (-not $vram) {
  # Autres cartes : la mémoire déclarée par le pilote (en octets).
  $cartes = Get-ItemProperty "HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*" -ErrorAction SilentlyContinue
  foreach ($c in $cartes) {
    $o = $c."HardwareInformation.qwMemorySize"
    if ($o) { $go = [math]::Round([double]$o / 1GB); if ($go -gt $vram) { $vram = $go } }
  }
}
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Write-Host "   Mémoire vive : $ram Go ; carte graphique : $vram Go"
if ($vram -ge 20) { $conseil = "qwen3.8:27b"; $pourquoi = "grosse carte graphique : les meilleures lettres (18 Go à télécharger)" }
elseif ($vram -ge 8 -or $ram -ge 16) { $conseil = "qwen3.5:9b"; $pourquoi = "le bon compromis (7 Go à télécharger)" }
else { $conseil = "qwen3.5:4b"; $pourquoi = "petite machine : rapide, lettres moins fines (3 Go à télécharger)" }
if (-not $Modele) {
  Write-Host "   Modèle conseillé : $conseil, $pourquoi."
  $Modele = Read-Choix "   Entrée pour l'accepter, ou tapez un autre nom de modèle Ollama" $conseil
}
if ($installes -contains $Modele -or $installes -contains "${Modele}:latest") {
  Write-Ok "$Modele est déjà installé."
} else {
  Write-Host "   Téléchargement de $Modele (cela peut prendre un moment)..."
  & $ollamaExe pull $Modele
  if ($LASTEXITCODE -ne 0) { Stop-Installation "Le téléchargement de $Modele a échoué. Vérifiez le nom sur https://ollama.com/library et votre connexion." }
  Write-Ok "$Modele installé."
}

# --- 5. Réglages ------------------------------------------------------------------------------------------------
Write-Etape "Réglages"
New-Item -ItemType Directory -Force -Path $Maison | Out-Null
if (-not (Test-Path $Reglages)) {
  $texte = (Get-Content (Join-Path $Projet "reglages.exemple.env") -Encoding UTF8) -replace "^JOBHUNTER_MODELES=.*", "JOBHUNTER_MODELES=$Modele"
  Set-Content -Path $Reglages -Value $texte -Encoding UTF8
  Write-Ok "Réglages écrits : $Reglages"
} elseif (-not (Select-String -Path $Reglages -Pattern "^\s*JOBHUNTER_MODELES=" -Quiet)) {
  Add-Content -Path $Reglages -Value "JOBHUNTER_MODELES=$Modele" -Encoding UTF8
  Write-Ok "Modèle ajouté à vos réglages : $Reglages"
} else {
  Write-Attention "Vos réglages existants sont gardés ($Reglages). Pour changer de modèle, modifiez la ligne JOBHUNTER_MODELES."
}

# --- 6. Python et les bibliothèques ----------------------------------------------------------------------------------
Write-Etape "Environnement Python (Python 3.12 et bibliothèques)"
$env:UV_PROJECT_ENVIRONMENT = Join-Path $Maison "venv"
Push-Location $Projet
try { & $uv sync --no-dev --inexact } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { Stop-Installation "La préparation de l'environnement Python a échoué (voir les messages ci-dessus)." }
Write-Ok "Environnement prêt : $env:UV_PROJECT_ENVIRONMENT"

# --- 7. Raccourcis ------------------------------------------------------------------------------------------
# « Job Hunter » l'allume en arrière-plan (sans fenêtre) et ouvre le navigateur ; « Arreter Job Hunter » l'éteint.
$bureau = [Environment]::GetFolderPath("Desktop")
$wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
function New-Raccourci($chemin, $script, $arguments, $icone) {
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($chemin)
  $s.TargetPath = $wscript
  $s.Arguments = "`"$(Join-Path $Projet $script)`" $arguments".Trim()
  $s.WorkingDirectory = $Projet
  $s.IconLocation = "$env:SystemRoot\System32\shell32.dll,$icone"
  $s.Save()
}
if (-not $SansRaccourci -and $bureau) {
  $lien = Join-Path $bureau "Job Hunter.lnk"
  $oui = if (Test-Path $lien) { "o" } else { Read-Choix "Créer les raccourcis « Job Hunter » et « Arreter Job Hunter » sur le bureau ? (o/n)" "o" }
  if ($oui -match "^[oOyY]") {
    New-Raccourci $lien "demarrer-discret.vbs" "ouvrir" 13
    New-Raccourci (Join-Path $bureau "Arreter Job Hunter.lnk") "arreter.vbs" "" 27
    Write-Ok "Raccourcis créés sur le bureau."
  }
  $demarrage = [Environment]::GetFolderPath("Startup")
  $auto = Join-Path $demarrage "Job Hunter.lnk"
  if ($demarrage -and -not (Test-Path $auto)) {
    $oui = Read-Choix "Allumer Job Hunter tout seul à l'ouverture de la session Windows ? (o/n)" "o"
    if ($oui -match "^[oOyY]") {
      New-Raccourci $auto "demarrer-discret.vbs" "" 13
      Write-Ok "Job Hunter s'allumera tout seul (pour l'enlever : supprimez « Job Hunter » dans shell:startup)."
    }
  }
}

Write-Host ""
Write-Host "Installation terminée." -ForegroundColor Green
Write-Host "Pour démarrer : double-cliquez sur le raccourci Job Hunter du bureau (ou sur demarrer.cmd) : http://127.0.0.1:8000"
if (-not $SansQuestion) { Read-Host "Entrée pour fermer" | Out-Null }

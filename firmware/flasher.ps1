# Choisit le programme de la carte. Sans -Envoyer, compile seulement.
#   .\firmware\flasher.ps1 http           serveur local (secrets.h)
#   .\firmware\flasher.ps1 https          serveur en ligne (%LOCALAPPDATA%\ColdChain\secrets.https.h)
#   .\firmware\flasher.ps1 mqtt           broker local (cold_chain_esp8266_mqtt\secrets.h)
#   .\firmware\flasher.ps1 http -Envoyer  compile puis programme la carte sur COM9
param(
    [Parameter(Mandatory)][ValidateSet('http', 'https', 'mqtt')][string]$Mode,
    [string]$Port = 'COM9',
    [switch]$Envoyer
)
$ErrorActionPreference = 'Stop'
$cli = Get-Command arduino-cli -ErrorAction SilentlyContinue
$cli = if ($cli) { $cli.Source } else { "$env:ProgramFiles\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" }
$name = if ($Mode -eq 'mqtt') { 'cold_chain_esp8266_mqtt' } else { 'cold_chain_esp8266' }
# Dossier prive : un programme compile contient les mots de passe, et le dossier Temp est partage.
$private = Join-Path $env:LOCALAPPDATA 'ColdChain'
New-Item -ItemType Directory -Force $private | Out-Null
$secrets = if ($Mode -eq 'https') { "$private\secrets.https.h" } else { "$PSScriptRoot\$name\secrets.h" }
if (-not (Test-Path $secrets)) { throw "Fichier absent : $secrets (voir secrets.example.h)" }

# Copie temporaire : les fichiers du projet ne sont jamais modifies.
$tmp = Join-Path $private "build-$([guid]::NewGuid())"
try {
    New-Item -ItemType Directory "$tmp\$name" | Out-Null
    Copy-Item "$PSScriptRoot\$name\$name.ino" "$tmp\$name"
    Copy-Item $secrets "$tmp\$name\secrets.h"
    $options = @('compile', '--fqbn', 'esp8266:esp8266:nodemcuv2', '--build-path', "$tmp\build")
    if ($Envoyer) { $options += @('--upload', '--port', $Port) }
    & $cli @options "$tmp\$name"
    if ($LASTEXITCODE) { throw "Echec ($Mode)" }
    Write-Host "OK : $Mode $(if ($Envoyer) { "installe sur $Port" } else { 'compile, carte inchangee' })"
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

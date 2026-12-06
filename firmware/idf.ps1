# ESP-IDF-Aufruf ohne Leerzeichen-Probleme (Windows).
# Voraussetzung (einmalig, siehe README): ESP-IDF v5.5 in C:\esp\esp-idf, Tools in C:\esp\tools,
# Verzeichnis-Link C:\esp\lk -> dieses Repo, Python 3.10.
#
#   .\firmware\idf.ps1 build
#   .\firmware\idf.ps1 -p COM5 flash monitor
#   .\firmware\idf.ps1 menuconfig
$py = Join-Path $env:LOCALAPPDATA "Programs\Python\Python310"
$env:PATH = "$py;$py\Scripts;" + $env:PATH
$env:IDF_TOOLS_PATH = "C:\esp\tools"
. C:\esp\esp-idf\export.ps1 *> $null
Push-Location C:\esp\lk\firmware
try {
    idf.py -B C:\esp\build_lk @args
} finally {
    Pop-Location
}

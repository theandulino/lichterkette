# ESP-IDF-Aufruf ohne Leerzeichen-Probleme (Windows).
# Voraussetzung (einmalig, siehe README): ESP-IDF v5.5 in C:\esp\esp-idf, Tools in C:\esp\tools,
# Verzeichnis-Link C:\esp\lk -> dieses Repo, Python 3.10.
#
#   .\firmware\idf.ps1 build
#   .\firmware\idf.ps1 -p COM5 flash monitor
#   .\firmware\idf.ps1 menuconfig
#
# Entwicklungsboard mit anderem Chip (eigener Build-Ordner und eigene sdkconfig,
# zusätzlich sdkconfig.defaults.<chip>):
#   $env:LK_TARGET = "esp32"; .\firmware\idf.ps1 -p COM3 flash monitor
$py = Join-Path $env:LOCALAPPDATA "Programs\Python\Python310"
$env:PATH = "$py;$py\Scripts;" + $env:PATH
$env:IDF_TOOLS_PATH = "C:\esp\tools"
. C:\esp\esp-idf\export.ps1 *> $null
$target = if ($env:LK_TARGET) { $env:LK_TARGET } else { "esp32c6" }
Push-Location C:\esp\lk\firmware
try {
    if ($target -eq "esp32c6") {
        idf.py -B C:\esp\build_lk @args
    } else {
        $b = "C:\esp\build_lk_$target"
        idf.py -B $b -D IDF_TARGET=$target -D SDKCONFIG="$b\sdkconfig" -D LK_DEPENDENCIES_LOCK="$b/dependencies.lock" `
            -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.$target" @args
    }
} finally {
    Pop-Location
}

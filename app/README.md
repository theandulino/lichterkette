# App (Flutter)

Folgt. Plattformen: Android + iOS. Grundlage ist die API in [../docs/api.md](../docs/api.md).

- Gerätesuche: `nsd` (mDNS/Bonjour, `_lichter._tcp`)
- Einrichtung: Espressif BLE-Provisioning (`flutter_blue_plus`)
- iOS: `NSLocalNetworkUsageDescription` + `NSBonjourServices` in der Info.plist
- iOS-Builds: macOS-Runner (GitHub Actions oder Codemagic)

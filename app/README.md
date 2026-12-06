# App „Lichterketten“ (Flutter, Android + iOS)

Findet alle Ketten im WLAN (mDNS `_lichter._tcp`) und steuert sie über die lokale API ([docs/api.md](../docs/api.md)).

- **Liste** nach Gruppen: an/aus, Helligkeit, Akkustand (mit Ladeanzeige)
- **Gruppen** gemeinsam schalten, dimmen und mit synchronem Effekt (gleiche Startzeit) starten
- **Detailansicht:** Effekte + Tempo, Akku (Spannung, USB, Laden), Timer (Wochentage, Helligkeit, Effekt),
  Name/Gruppe, Kettentyp, Identifizieren, Koppeln, Neustart
- **Haushaltsschlüssel** (32 Byte) im sicheren Speicher; Befehle werden per HMAC-SHA256 signiert.
  Für ein zweites Handy den Schlüssel unter Einstellungen kopieren und dort übernehmen.
- **Neue Kette:** WLAN per Bluetooth mit der Espressif-App „ESP BLE Provisioning“ einrichten
  (Proof of Possession `lichterkette`), danach in dieser App koppeln.

## Bauen

```powershell
flutter pub get
flutter analyze
flutter test
flutter build apk --release        # -> build\app\outputs\flutter-apk\app-release.apk
```

Unter Windows mit langem Temp-Pfad: vor `flutter build` `TEMP`/`TMP` auf einen kurzen Ordner setzen
(z. B. `C:\dev\tmp`), sonst bricht Gradle mit „Unable to establish loopback connection“ ab.

iOS: baut bei jedem Push auf GitHub Actions (macOS-Runner, ohne Signatur). Zum Installieren auf dem
iPhone braucht es einen Apple-Developer-Account (Signatur, TestFlight).

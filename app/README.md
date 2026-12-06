# App „Lichterketten“ (Flutter, Android + iOS)

Findet alle Ketten im WLAN (mDNS `_lichter._tcp`) und steuert sie über die lokale API ([docs/api.md](../docs/api.md)).

- **Liste** nach Gruppen: an/aus, Helligkeit, Akkustand mit Ladeanzeige, Restlaufzeit bzw. „voll in …“
- **Gruppen** gemeinsam schalten, dimmen und mit synchronem Effekt (gleiche Startzeit) starten
- **Globale Timer** (Wecker-Symbol in der Gruppenzeile): ein Timer für alle Ketten bzw. die ganze Gruppe;
  anlegen, ändern, pausieren und löschen wirkt auf allen Ketten
- **Detailansicht:** Effekte + Tempo, Akku (Spannung, mAh, Strom, Restlaufzeit jetzt / bei 100 % / aus,
  Ladezeit bis voll mit Uhrzeit, Laufzeit-Rechner, Akkukapazität einstellbar), Timer (Wochentage,
  Helligkeit, Effekt), Name/Gruppe, Kettentyp, Identifizieren, Koppeln, Neustart, Entfernen
- **Statistik (opt-in):** Nur wenn mit `--dart-define=TELEMETRY_URL=…` gebaut: fragt beim ersten Start,
  sendet dann 1×/Tag eine anonyme Meldung ([docs/datenschutz.md](../docs/datenschutz.md)); abschaltbar in
  den Einstellungen, dort auch „Was wird gesendet?“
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

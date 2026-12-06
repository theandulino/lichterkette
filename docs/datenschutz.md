# Datenschutz

## Ketten und App

Die Lichterketten und die App arbeiten nur in deinem eigenen WLAN. Steuerbefehle, Akkustand,
Timer und Namen verlassen dein Netz nicht. Es gibt kein Konto und keine Cloud.

## Anonyme Nutzungsstatistik (freiwillig)

Wenn die App mit Statistik-Server gebaut wurde, fragt sie beim ersten Start, ob sie eine anonyme
Statistik senden darf. Ohne deine Zustimmung wird nichts gesendet. Du kannst die Entscheidung
jederzeit unter **Einstellungen → Anonyme Nutzungsstatistik** ändern. Unter **„Was wird gesendet?“**
zeigt die App den genauen Inhalt an.

**Was:** einmal am Tag

| Feld | Beispiel | Zweck |
|---|---|---|
| zufällige Installations-ID | `3f9c…` (32 Zeichen) | aktive Installationen zählen, ohne Doppelzählung |
| App-Version | `0.2.0` | wissen, welche Versionen noch im Einsatz sind |
| Plattform | `android` / `ios` | |
| Anzahl gefundener Ketten | `3` | |
| Firmware-Versionen der Ketten | `["0.2.0"]` | Updates planen |

Die ID wird zufällig erzeugt und hat keinen Bezug zu dir, deinem Handy oder deinen Ketten.
Schaltest du die Statistik aus, löscht die App die ID; beim erneuten Einschalten entsteht eine neue.

**Was nicht:** keine Namen, keine Gruppen, keine WLAN-Daten, keine Geräte-IDs der Ketten,
kein Standort. Die IP-Adresse wird technisch beim Senden übertragen, vom Server aber **nicht
gespeichert** (keine Zugriffsprotokolle).

**Wo:** ein eigener Server des Betreibers bei der Hetzner Online GmbH in Deutschland
(Auftragsverarbeiter). Die Daten verlassen die EU nicht. Rohdaten werden nach 400 Tagen
automatisch gelöscht.

**Rechtsgrundlage:** deine Einwilligung (Art. 6 Abs. 1 lit. a DSGVO), jederzeit widerrufbar.

**Verantwortlich / Kontakt:** Andreas Astner, Alpfahrt 63 5500 Bischofshofen, astner.andreas@gmx.at

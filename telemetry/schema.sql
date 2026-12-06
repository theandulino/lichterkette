-- Anonyme Nutzungsstatistik der App (opt-in). Eine Zeile pro Installation und Tag.
-- Es werden keine IP-Adressen, Namen oder WLAN-Daten gespeichert.
CREATE TABLE IF NOT EXISTS pings (
  day      TEXT    NOT NULL,           -- UTC-Datum, z. B. 2026-12-06
  install  TEXT    NOT NULL,           -- zufällige ID der App-Installation (32 Hex-Zeichen)
  app      TEXT    NOT NULL,           -- App-Version
  platform TEXT    NOT NULL,           -- android / ios
  chains   INTEGER NOT NULL,           -- Anzahl gefundener Ketten
  fw       TEXT    NOT NULL,           -- JSON-Liste der Firmware-Versionen, z. B. ["0.2.0"]
  PRIMARY KEY (day, install)
);
CREATE INDEX IF NOT EXISTS pings_install ON pings (install);

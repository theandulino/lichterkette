#pragma once

#include <stdbool.h>
#include "esp_err.h"

/** WLAN starten: BLE-Einrichtung, falls noch keine Zugangsdaten vorhanden. */
esp_err_t lk_net_start(void);

bool lk_net_connected(void);
int lk_net_rssi(void);

bool lk_net_time_synced(void);
void lk_net_mark_time_synced(const char *source);

/** mDNS-Name/TXT nach Konfigurationsänderung aktualisieren. */
void lk_net_update_mdns(void);

/** WLAN-Daten + Schlüssel löschen und neu starten. Kehrt nicht zurück. */
void lk_net_factory_reset(void);

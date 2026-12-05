#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

/* 2x NiMH AA in Reihe (2,0-2,9 V), Lader LTC4060 */
typedef struct {
    uint16_t mv;   /* gefiltert, lastkompensiert */
    uint8_t pct;   /* 0-100, Software-Coulomb-Zähler mit Spannungsabgleich */
    bool usb;      /* LTC4060 ~ACP: Eingangsspannung vorhanden */
    bool charging; /* LTC4060 ~CHRG: lädt */
    bool full;     /* USB vorhanden, Laden beendet */
    bool low;      /* unter low_mv, ohne USB */
    bool critical; /* unter cutoff_mv, ohne USB */
} lk_battery_status_t;

esp_err_t lk_battery_init(void);

/**
 * Neue Messung + Ladesteuerung. Regelmäßig aufrufen (z. B. alle 20 s).
 * load = mittleres LED-Tastverhältnis 0..1.
 */
void lk_battery_update(float load, lk_battery_status_t *out);

/** Letzte Messung (ohne neue ADC-Messung). */
void lk_battery_get(lk_battery_status_t *out);

/** Akkustand (Coulomb-Zähler) im NVS sichern, z. B. vor dem Deep-Sleep. */
void lk_battery_save(void);

#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

/* 2x NiMH AA in Reihe (2,0-2,9 V) */
typedef struct {
    uint16_t mv;   /* gefiltert, lastkompensiert */
    uint8_t pct;   /* 0-100 (NiMH-Kurve ist flach -> grobe Schätzung) */
    bool usb;      /* USB-Spannung vorhanden */
    bool charging; /* Ladestrom fließt */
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

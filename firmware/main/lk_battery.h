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

/* Schätzungen für die App. Zeiten in Minuten, -1 = unbekannt / nicht zutreffend. */
typedef struct {
    uint16_t mah;          /* Restladung (Coulomb-Zähler) */
    uint16_t capacity_mah; /* eingestellte Kapazität einer Zelle */
    int16_t ma;            /* Akkustrom: + lädt, - entlädt, 0 = USB, Laden beendet */
    int32_t runtime_min;   /* Restlaufzeit mit der aktuellen Einstellung (ohne USB) */
    int32_t runtime_max_min; /* ... bei 100 % konstant */
    int32_t runtime_off_min; /* ... mit LEDs aus (WLAN bleibt erreichbar) */
    int32_t charge_min;    /* bis voll, nur beim Laden */
} lk_battery_estimate_t;

/** load / load_max = mittleres LED-Tastverhältnis jetzt bzw. bei 100 % (siehe lk_led_expected_load). */
void lk_battery_estimate(float load, float load_max, lk_battery_estimate_t *out);

/** Kapazität einer Zelle in mAh (500-3000), im NVS gespeichert. Der Akkustand in % bleibt erhalten. */
uint16_t lk_battery_capacity(void);
esp_err_t lk_battery_set_capacity(uint16_t mah);

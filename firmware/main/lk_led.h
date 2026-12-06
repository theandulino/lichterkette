#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum {
    LK_FX_STATIC = 0,
    LK_FX_BREATHE,
    LK_FX_BLINK,
    LK_FX_ALTERNATE, /* nur antiparallele Ketten */
    LK_FX_COUNT,
} lk_fx_type_t;

typedef struct {
    lk_fx_type_t type;
    uint32_t period_ms;
    int64_t start_ms; /* Unix-ms, Bezugspunkt für die Phase (Synchronisation) */
} lk_effect_t;

typedef struct {
    bool on;
    uint8_t brightness; /* 0-100, wahrgenommen */
    lk_effect_t effect;
} lk_led_state_t;

esp_err_t lk_led_init(void);

/** Setzt den Sollzustand. transition_ms gilt für An/Aus/Helligkeit bei "static". */
void lk_led_set(const lk_led_state_t *st, uint32_t transition_ms);
void lk_led_get(lk_led_state_t *out);

/** 3x blinken, danach Zustand wiederherstellen. */
void lk_led_identify(void);
/** n-mal blinken (Akkustand), danach Zustand wiederherstellen. */
void lk_led_show_level(int n);

/** Maximale wahrgenommene Helligkeit 0..1 (z. B. 0.3 bei schwachem Akku). */
void lk_led_set_limit(float limit);

/** Mittleres Tastverhältnis 0..1 (für die Lastkompensation der Akkumessung). */
float lk_led_load_fraction(void);

/**
 * Mittleres Tastverhältnis 0..1 eines Zustands über eine ganze Effektperiode
 * (inkl. Gamma, Kettentyp und Helligkeitsgrenze). Für Laufzeit-Schätzungen.
 */
float lk_led_expected_load(const lk_led_state_t *st);

/** Nach Änderung des Kettentyps aufrufen. */
void lk_led_reconfigure(void);

const char *lk_fx_to_str(lk_fx_type_t t);
bool lk_fx_from_str(const char *s, lk_fx_type_t *out);
uint32_t lk_fx_default_period(lk_fx_type_t t);

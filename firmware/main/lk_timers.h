#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "lk_led.h"

#define LK_TIMERS_MAX 8

typedef struct {
    bool enabled;
    uint8_t days;     /* Bit 0 = Montag ... Bit 6 = Sonntag (Einschalt-Tag) */
    uint16_t on_min;  /* Minuten seit Mitternacht */
    uint16_t off_min;
    uint8_t brightness;
    lk_effect_t effect; /* start_ms wird beim Auslösen gesetzt */
} lk_timer_t;

esp_err_t lk_timers_init(void);
int lk_timers_get(lk_timer_t *out); /* liefert Anzahl */
esp_err_t lk_timers_set(const lk_timer_t *t, int n);

#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum {
    LK_CHAIN_SINGLE = 0,       /* alle LEDs gleich gepolt */
    LK_CHAIN_ANTIPARALLEL = 1, /* zwei Hälften, gegenpolig */
} lk_chain_t;

typedef struct {
    char name[32];
    char group[32];
    char tz[64];
    lk_chain_t chain;
    uint16_t low_mv;    /* 2 Zellen NiMH */
    uint16_t cutoff_mv; /* 2 Zellen NiMH */
} lk_config_t;

void lk_config_init(void);
lk_config_t lk_config_get(void);
esp_err_t lk_config_set(const lk_config_t *cfg);

/** Eindeutige Geräte-ID (12 Hex-Zeichen, WLAN-MAC). */
const char *lk_device_id(void);

const char *lk_chain_to_str(lk_chain_t c);
bool lk_chain_from_str(const char *s, lk_chain_t *out);

/* Kleine NVS-Helfer (Namespace "lk") */
esp_err_t lk_nvs_get_blob(const char *key, void *buf, size_t size);
esp_err_t lk_nvs_set_blob(const char *key, const void *buf, size_t size);
esp_err_t lk_nvs_get_u8(const char *key, uint8_t *out);
esp_err_t lk_nvs_set_u8(const char *key, uint8_t v);
esp_err_t lk_nvs_erase(const char *key);

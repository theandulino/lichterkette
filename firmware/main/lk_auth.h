#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "mbedtls/md.h"

typedef enum {
    LK_AUTH_SKIP,  /* nicht gekoppelt & unsigniert erlaubt: keine Prüfung */
    LK_AUTH_CHECK, /* Body per lk_auth_update() einspeisen, dann lk_auth_finish() */
    LK_AUTH_FAIL,  /* Header fehlt oder Zeit außerhalb des Fensters */
} lk_auth_begin_t;

typedef struct {
    mbedtls_md_context_t md;
    int64_t t_ms;
    bool active;
} lk_auth_req_t;

void lk_auth_init(void);

bool lk_auth_is_paired(void);
void lk_auth_open_pairing(uint32_t seconds);
bool lk_auth_pairing_open(void);

/** key_hex: 64 Hex-Zeichen. ESP_ERR_INVALID_STATE wenn Kopplung geschlossen. */
esp_err_t lk_auth_pair(const char *key_hex);
void lk_auth_clear(void);

/** time_str darf NULL sein (Header fehlt). */
lk_auth_begin_t lk_auth_begin(lk_auth_req_t *a, const char *method, const char *path,
                              const char *time_str);
void lk_auth_update(lk_auth_req_t *a, const void *data, size_t len);
/** Prüft die Signatur und gibt den Kontext frei. sig_hex darf NULL sein (-> false). */
bool lk_auth_finish(lk_auth_req_t *a, const char *sig_hex);

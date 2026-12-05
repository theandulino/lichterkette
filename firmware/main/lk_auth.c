#include "lk_auth.h"

#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "lk_config.h"
#include "lk_net.h"
#include "lk_util.h"

static const char *TAG = "lk_auth";

#define KEY_LEN        32
#define TIME_WINDOW_MS 30000
#define REPLAY_SLOTS   16

static uint8_t s_key[KEY_LEN];
static bool s_paired;
static int64_t s_pair_until_us;
static uint8_t s_recent[REPLAY_SLOTS][8];
static int s_recent_idx;
static SemaphoreHandle_t s_mtx;

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static bool parse_hex(const char *hex, uint8_t *out, size_t len)
{
    if (strlen(hex) != len * 2) {
        return false;
    }
    for (size_t i = 0; i < len; i++) {
        int hi = hexval(hex[2 * i]), lo = hexval(hex[2 * i + 1]);
        if (hi < 0 || lo < 0) {
            return false;
        }
        out[i] = (uint8_t)((hi << 4) | lo);
    }
    return true;
}

void lk_auth_init(void)
{
    s_mtx = xSemaphoreCreateMutex();
    s_paired = lk_nvs_get_blob("authkey", s_key, KEY_LEN) == ESP_OK;
    ESP_LOGI(TAG, "gekoppelt: %s", s_paired ? "ja" : "nein");
}

bool lk_auth_is_paired(void)
{
    return s_paired;
}

void lk_auth_open_pairing(uint32_t seconds)
{
    s_pair_until_us = esp_timer_get_time() + (int64_t)seconds * 1000000;
    ESP_LOGI(TAG, "Kopplungsfenster für %lu s offen", (unsigned long)seconds);
}

bool lk_auth_pairing_open(void)
{
    return esp_timer_get_time() < s_pair_until_us;
}

esp_err_t lk_auth_pair(const char *key_hex)
{
    uint8_t key[KEY_LEN];
    if (!key_hex || !parse_hex(key_hex, key, KEY_LEN)) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_paired && !lk_auth_pairing_open()) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t err = lk_nvs_set_blob("authkey", key, KEY_LEN);
    if (err != ESP_OK) {
        return err;
    }
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    memcpy(s_key, key, KEY_LEN);
    s_paired = true;
    s_pair_until_us = 0;
    memset(s_recent, 0, sizeof(s_recent));
    xSemaphoreGive(s_mtx);
    ESP_LOGI(TAG, "gekoppelt");
    return ESP_OK;
}

void lk_auth_clear(void)
{
    lk_nvs_erase("authkey");
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    memset(s_key, 0, KEY_LEN);
    s_paired = false;
    xSemaphoreGive(s_mtx);
}

lk_auth_begin_t lk_auth_begin(lk_auth_req_t *a, const char *method, const char *path,
                              const char *time_str)
{
    memset(a, 0, sizeof(*a));
    if (!s_paired) {
        /* Ohne Schlüssel lässt sich nichts prüfen */
#if CONFIG_LK_AUTH_ALLOW_UNPAIRED
        return LK_AUTH_SKIP;
#else
        return LK_AUTH_FAIL;
#endif
    }
    if (!time_str) {
        return LK_AUTH_FAIL;
    }
    char *end = NULL;
    long long t = strtoll(time_str, &end, 10);
    if (!end || *end != 0 || t <= 0) {
        return LK_AUTH_FAIL;
    }
    if (lk_net_time_synced()) {
        int64_t diff = lk_now_ms() - (int64_t)t;
        if (diff > TIME_WINDOW_MS || diff < -TIME_WINDOW_MS) {
            ESP_LOGW(TAG, "Zeit außerhalb des Fensters (%lld ms)", (long long)diff);
            return LK_AUTH_FAIL;
        }
    }
    a->t_ms = (int64_t)t;

    mbedtls_md_init(&a->md);
    if (mbedtls_md_setup(&a->md, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1) != 0) {
        mbedtls_md_free(&a->md);
        return LK_AUTH_FAIL;
    }
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    mbedtls_md_hmac_starts(&a->md, s_key, KEY_LEN);
    xSemaphoreGive(s_mtx);
    a->active = true;

    mbedtls_md_hmac_update(&a->md, (const uint8_t *)method, strlen(method));
    mbedtls_md_hmac_update(&a->md, (const uint8_t *)"\n", 1);
    mbedtls_md_hmac_update(&a->md, (const uint8_t *)path, strlen(path));
    mbedtls_md_hmac_update(&a->md, (const uint8_t *)"\n", 1);
    mbedtls_md_hmac_update(&a->md, (const uint8_t *)time_str, strlen(time_str));
    mbedtls_md_hmac_update(&a->md, (const uint8_t *)"\n", 1);
    return LK_AUTH_CHECK;
}

void lk_auth_update(lk_auth_req_t *a, const void *data, size_t len)
{
    if (a->active && len > 0) {
        mbedtls_md_hmac_update(&a->md, data, len);
    }
}

bool lk_auth_finish(lk_auth_req_t *a, const char *sig_hex)
{
    if (!a->active) {
        return false;
    }
    uint8_t mac[32], given[32];
    mbedtls_md_hmac_finish(&a->md, mac);
    mbedtls_md_free(&a->md);
    a->active = false;

    if (!sig_hex || !parse_hex(sig_hex, given, sizeof(given))) {
        return false;
    }
    uint8_t diff = 0;
    for (size_t i = 0; i < sizeof(mac); i++) {
        diff |= mac[i] ^ given[i];
    }
    if (diff != 0) {
        ESP_LOGW(TAG, "falsche Signatur");
        return false;
    }

    xSemaphoreTake(s_mtx, portMAX_DELAY);
    for (int i = 0; i < REPLAY_SLOTS; i++) {
        if (memcmp(s_recent[i], mac, 8) == 0) {
            xSemaphoreGive(s_mtx);
            ESP_LOGW(TAG, "Replay erkannt");
            return false;
        }
    }
    memcpy(s_recent[s_recent_idx], mac, 8);
    s_recent_idx = (s_recent_idx + 1) % REPLAY_SLOTS;
    xSemaphoreGive(s_mtx);

    /* Noch keine Uhrzeit? Zeit aus der signierten Anfrage übernehmen. */
    if (!lk_net_time_synced()) {
        struct timeval tv = {
            .tv_sec = (time_t)(a->t_ms / 1000),
            .tv_usec = (suseconds_t)((a->t_ms % 1000) * 1000),
        };
        settimeofday(&tv, NULL);
        lk_net_mark_time_synced("app");
    }
    return true;
}

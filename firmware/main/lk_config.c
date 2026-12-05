#include "lk_config.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "nvs.h"

static const char *TAG = "lk_config";
static const char *NS = "lk";

#define CFG_VERSION 1

typedef struct {
    uint8_t version;
    lk_config_t cfg;
} stored_cfg_t;

static lk_config_t s_cfg;
static SemaphoreHandle_t s_mtx;
static char s_id[13];

static void set_defaults(lk_config_t *c)
{
    memset(c, 0, sizeof(*c));
    strlcpy(c->name, "Lichterkette", sizeof(c->name));
    strlcpy(c->tz, "CET-1CEST,M3.5.0,M10.5.0/3", sizeof(c->tz));
    c->chain = LK_CHAIN_SINGLE;
    c->low_mv = 2300;    /* 1,15 V/Zelle */
    c->cutoff_mv = 2100; /* 1,05 V/Zelle: schützt die schwächere Zelle vor Umpolung */
}

static void apply_tz(const char *tz)
{
    setenv("TZ", tz, 1);
    tzset();
}

void lk_config_init(void)
{
    s_mtx = xSemaphoreCreateMutex();

    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    snprintf(s_id, sizeof(s_id), "%02x%02x%02x%02x%02x%02x",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);

    stored_cfg_t st;
    if (lk_nvs_get_blob("cfg", &st, sizeof(st)) == ESP_OK && st.version == CFG_VERSION) {
        s_cfg = st.cfg;
        /* Strings defensiv terminieren */
        s_cfg.name[sizeof(s_cfg.name) - 1] = 0;
        s_cfg.group[sizeof(s_cfg.group) - 1] = 0;
        s_cfg.tz[sizeof(s_cfg.tz) - 1] = 0;
    } else {
        ESP_LOGI(TAG, "keine gültige Konfiguration, nutze Standardwerte");
        set_defaults(&s_cfg);
    }
    apply_tz(s_cfg.tz);
}

lk_config_t lk_config_get(void)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    lk_config_t c = s_cfg;
    xSemaphoreGive(s_mtx);
    return c;
}

esp_err_t lk_config_set(const lk_config_t *cfg)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    bool tz_changed = strcmp(s_cfg.tz, cfg->tz) != 0;
    s_cfg = *cfg;
    stored_cfg_t st = {.version = CFG_VERSION, .cfg = s_cfg};
    xSemaphoreGive(s_mtx);

    if (tz_changed) {
        apply_tz(cfg->tz);
    }
    return lk_nvs_set_blob("cfg", &st, sizeof(st));
}

const char *lk_device_id(void)
{
    return s_id;
}

const char *lk_chain_to_str(lk_chain_t c)
{
    return c == LK_CHAIN_ANTIPARALLEL ? "antiparallel" : "single";
}

bool lk_chain_from_str(const char *s, lk_chain_t *out)
{
    if (strcmp(s, "single") == 0) {
        *out = LK_CHAIN_SINGLE;
        return true;
    }
    if (strcmp(s, "antiparallel") == 0) {
        *out = LK_CHAIN_ANTIPARALLEL;
        return true;
    }
    return false;
}

/* ---- NVS-Helfer ---- */

esp_err_t lk_nvs_get_blob(const char *key, void *buf, size_t size)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READONLY, &h);
    if (err != ESP_OK) {
        return err;
    }
    size_t len = size;
    err = nvs_get_blob(h, key, buf, &len);
    nvs_close(h);
    if (err == ESP_OK && len != size) {
        return ESP_ERR_INVALID_SIZE;
    }
    return err;
}

esp_err_t lk_nvs_set_blob(const char *key, const void *buf, size_t size)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_set_blob(h, key, buf, size);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

esp_err_t lk_nvs_get_u8(const char *key, uint8_t *out)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READONLY, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_get_u8(h, key, out);
    nvs_close(h);
    return err;
}

esp_err_t lk_nvs_set_u8(const char *key, uint8_t v)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_set_u8(h, key, v);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

esp_err_t lk_nvs_erase(const char *key)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_erase_key(h, key);
    if (err == ESP_OK || err == ESP_ERR_NVS_NOT_FOUND) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

/* HTTP/JSON-API, Spezifikation: docs/api.md */
#include "lk_api.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "esp_app_desc.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_pm.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "lk_auth.h"
#include "lk_battery.h"
#include "lk_config.h"
#include "lk_led.h"
#include "lk_net.h"
#include "lk_timers.h"
#include "lk_util.h"

static const char *TAG = "lk_api";

#define MAX_BODY    3072
#define OTA_CHUNK   4096
#define DEFAULT_TRANSITION_MS 400

static esp_timer_handle_t s_restart_timer;
static esp_timer_handle_t s_reset_timer;
static esp_pm_lock_handle_t s_lock_nosleep;
static esp_pm_lock_handle_t s_lock_cpu;

/* ---------- Hilfsfunktionen ---------- */

static void restart_cb(void *arg)
{
    esp_restart();
}

static void reset_cb(void *arg)
{
    lk_net_factory_reset();
}

static esp_err_t send_json(httpd_req_t *req, cJSON *root)
{
    char *s = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (!s) {
        httpd_resp_send_500(req);
        return ESP_FAIL;
    }
    httpd_resp_set_type(req, "application/json");
    esp_err_t r = httpd_resp_sendstr(req, s);
    cJSON_free(s);
    return r;
}

static esp_err_t send_err(httpd_req_t *req, const char *status, const char *code, const char *msg)
{
    cJSON *o = cJSON_CreateObject();
    cJSON_AddStringToObject(o, "error", code);
    cJSON_AddStringToObject(o, "message", msg);
    httpd_resp_set_status(req, status);
    return send_json(req, o);
}

static esp_err_t send_ok(httpd_req_t *req)
{
    cJSON *o = cJSON_CreateObject();
    cJSON_AddBoolToObject(o, "ok", true);
    return send_json(req, o);
}

static const char *method_str(int m)
{
    switch (m) {
    case HTTP_GET: return "GET";
    case HTTP_POST: return "POST";
    case HTTP_PUT: return "PUT";
    case HTTP_DELETE: return "DELETE";
    default: return "?";
    }
}

/*
 * Liest den Body (max. cap-1 Bytes, nullterminiert) und prüft die Signatur.
 * Bei Fehler wurde bereits eine Antwort gesendet und es wird ESP_FAIL geliefert.
 */
static esp_err_t read_signed_body(httpd_req_t *req, char *buf, size_t cap, size_t *out_len)
{
    if (req->content_len >= cap) {
        send_err(req, "413 Payload Too Large", "too_large", "body too large");
        return ESP_FAIL;
    }
    size_t got = 0;
    while (got < req->content_len) {
        int r = httpd_req_recv(req, buf + got, req->content_len - got);
        if (r == HTTPD_SOCK_ERR_TIMEOUT) {
            continue;
        }
        if (r <= 0) {
            send_err(req, "400 Bad Request", "invalid_value", "body read failed");
            return ESP_FAIL;
        }
        got += r;
    }
    buf[got] = 0;
    *out_len = got;

    char t[24] = {0}, sig[72] = {0};
    bool has_t = httpd_req_get_hdr_value_str(req, "X-LK-Time", t, sizeof(t)) == ESP_OK;
    bool has_sig = httpd_req_get_hdr_value_str(req, "X-LK-Sig", sig, sizeof(sig)) == ESP_OK;

    lk_auth_req_t a;
    lk_auth_begin_t ar = lk_auth_begin(&a, method_str(req->method), req->uri, has_t ? t : NULL);
    if (ar == LK_AUTH_FAIL) {
        send_err(req, "401 Unauthorized", "unauthorized", "missing header or time out of window");
        return ESP_FAIL;
    }
    if (ar == LK_AUTH_CHECK) {
        lk_auth_update(&a, buf, got);
        if (!lk_auth_finish(&a, has_sig ? sig : NULL)) {
            send_err(req, "401 Unauthorized", "unauthorized", "bad signature");
            return ESP_FAIL;
        }
    }
    return ESP_OK;
}

static cJSON *parse_body(httpd_req_t *req, const char *buf, size_t len)
{
    cJSON *j = cJSON_ParseWithLength(buf, len);
    if (!j || !cJSON_IsObject(j)) {
        cJSON_Delete(j);
        send_err(req, "400 Bad Request", "invalid_json", "body must be a JSON object");
        return NULL;
    }
    return j;
}

/* ---------- JSON <-> Strukturen ---------- */

static cJSON *effect_to_json(const lk_effect_t *e)
{
    cJSON *o = cJSON_CreateObject();
    cJSON_AddStringToObject(o, "type", lk_fx_to_str(e->type));
    if (e->type != LK_FX_STATIC) {
        cJSON_AddNumberToObject(o, "period_ms", e->period_ms);
        cJSON_AddNumberToObject(o, "start", (double)e->start_ms);
    }
    return o;
}

/* Liefert NULL bei Erfolg, sonst den Fehlercode. */
static const char *effect_from_json(const cJSON *j, lk_effect_t *e, lk_chain_t chain)
{
    const cJSON *type = cJSON_GetObjectItem(j, "type");
    if (!cJSON_IsString(type) || !lk_fx_from_str(type->valuestring, &e->type)) {
        return "unknown_effect";
    }
    if (e->type == LK_FX_ALTERNATE && chain != LK_CHAIN_ANTIPARALLEL) {
        return "unsupported_effect";
    }
    const cJSON *p = cJSON_GetObjectItem(j, "period_ms");
    if (cJSON_IsNumber(p)) {
        if (p->valuedouble < 200 || p->valuedouble > 600000) {
            return "invalid_value";
        }
        e->period_ms = (uint32_t)p->valuedouble;
    } else {
        e->period_ms = lk_fx_default_period(e->type);
    }
    const cJSON *s = cJSON_GetObjectItem(j, "start");
    e->start_ms = cJSON_IsNumber(s) ? (int64_t)s->valuedouble : lk_now_ms();
    return NULL;
}

static cJSON *state_to_json(void)
{
    lk_led_state_t st;
    lk_led_get(&st);
    lk_battery_status_t b;
    lk_battery_get(&b);

    cJSON *o = cJSON_CreateObject();
    cJSON_AddBoolToObject(o, "on", st.on);
    cJSON_AddNumberToObject(o, "brightness", st.brightness);
    cJSON_AddItemToObject(o, "effect", effect_to_json(&st.effect));
    cJSON *bat = cJSON_AddObjectToObject(o, "battery");
    cJSON_AddNumberToObject(bat, "mv", b.mv);
    cJSON_AddNumberToObject(bat, "pct", b.pct);
    cJSON_AddBoolToObject(bat, "usb", b.usb);
    cJSON_AddBoolToObject(bat, "charging", b.charging);
    cJSON_AddBoolToObject(bat, "full", b.full);
    cJSON_AddBoolToObject(bat, "low", b.low);

    /* Schätzungen: Last jetzt und bei 100 % konstant */
    lk_led_state_t max = st;
    max.on = true;
    max.brightness = 100;
    max.effect.type = LK_FX_STATIC;
    lk_battery_estimate_t e;
    lk_battery_estimate(lk_led_expected_load(&st), lk_led_expected_load(&max), &e);
    cJSON_AddNumberToObject(bat, "mah", e.mah);
    cJSON_AddNumberToObject(bat, "capacity_mah", e.capacity_mah);
    cJSON_AddNumberToObject(bat, "ma", e.ma);
    if (e.runtime_min >= 0) cJSON_AddNumberToObject(bat, "runtime_min", e.runtime_min);
    if (e.runtime_max_min >= 0) cJSON_AddNumberToObject(bat, "runtime_max_min", e.runtime_max_min);
    if (e.runtime_off_min >= 0) cJSON_AddNumberToObject(bat, "runtime_off_min", e.runtime_off_min);
    if (e.charge_min >= 0) cJSON_AddNumberToObject(bat, "charge_min", e.charge_min);
    return o;
}

static cJSON *config_to_json(void)
{
    lk_config_t c = lk_config_get();
    cJSON *o = cJSON_CreateObject();
    cJSON_AddStringToObject(o, "name", c.name);
    cJSON_AddStringToObject(o, "group", c.group);
    cJSON_AddStringToObject(o, "chain", lk_chain_to_str(c.chain));
    cJSON_AddStringToObject(o, "tz", c.tz);
    cJSON_AddNumberToObject(o, "low_mv", c.low_mv);
    cJSON_AddNumberToObject(o, "cutoff_mv", c.cutoff_mv);
    cJSON_AddNumberToObject(o, "capacity_mah", lk_battery_capacity());
    return o;
}

static void fmt_hhmm(char *buf, size_t n, uint16_t min)
{
    snprintf(buf, n, "%02u:%02u", (unsigned)(min / 60), (unsigned)(min % 60));
}

static bool parse_hhmm(const char *s, uint16_t *out)
{
    unsigned h, m;
    char tail;
    if (sscanf(s, "%u:%u%c", &h, &m, &tail) != 2 || h > 23 || m > 59) {
        return false;
    }
    *out = (uint16_t)(h * 60 + m);
    return true;
}

static cJSON *timers_to_json(void)
{
    lk_timer_t t[LK_TIMERS_MAX];
    int n = lk_timers_get(t);
    cJSON *o = cJSON_CreateObject();
    cJSON *arr = cJSON_AddArrayToObject(o, "timers");
    for (int i = 0; i < n; i++) {
        cJSON *e = cJSON_CreateObject();
        cJSON_AddBoolToObject(e, "enabled", t[i].enabled);
        cJSON *days = cJSON_AddArrayToObject(e, "days");
        for (int d = 0; d < 7; d++) {
            if ((t[i].days >> d) & 1) {
                cJSON_AddItemToArray(days, cJSON_CreateNumber(d + 1));
            }
        }
        char buf[8];
        fmt_hhmm(buf, sizeof(buf), t[i].on_min);
        cJSON_AddStringToObject(e, "on", buf);
        fmt_hhmm(buf, sizeof(buf), t[i].off_min);
        cJSON_AddStringToObject(e, "off", buf);
        cJSON_AddNumberToObject(e, "brightness", t[i].brightness);
        cJSON *fx = cJSON_CreateObject();
        cJSON_AddStringToObject(fx, "type", lk_fx_to_str(t[i].effect.type));
        if (t[i].effect.type != LK_FX_STATIC) {
            cJSON_AddNumberToObject(fx, "period_ms", t[i].effect.period_ms);
        }
        cJSON_AddItemToObject(e, "effect", fx);
        cJSON_AddItemToArray(arr, e);
    }
    return o;
}

/* ---------- Handler ---------- */

static esp_err_t info_get(httpd_req_t *req)
{
    lk_config_t c = lk_config_get();
    cJSON *o = cJSON_CreateObject();
    cJSON_AddStringToObject(o, "id", lk_device_id());
    cJSON_AddStringToObject(o, "name", c.name);
    cJSON_AddStringToObject(o, "group", c.group);
    cJSON_AddStringToObject(o, "fw", esp_app_get_description()->version);
    cJSON_AddNumberToObject(o, "api", 1);
    cJSON_AddStringToObject(o, "chain", lk_chain_to_str(c.chain));
    cJSON_AddBoolToObject(o, "paired", lk_auth_is_paired());
    cJSON_AddBoolToObject(o, "pairing_open", lk_auth_pairing_open());
    cJSON_AddBoolToObject(o, "time_synced", lk_net_time_synced());
    cJSON_AddNumberToObject(o, "rssi", lk_net_rssi());
    cJSON_AddNumberToObject(o, "uptime_s", (double)(esp_timer_get_time() / 1000000));
    return send_json(req, o);
}

static esp_err_t state_get(httpd_req_t *req)
{
    return send_json(req, state_to_json());
}

static esp_err_t state_post(httpd_req_t *req)
{
    char buf[MAX_BODY];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    cJSON *j = parse_body(req, buf, len);
    if (!j) {
        return ESP_OK;
    }

    lk_led_state_t st;
    lk_led_get(&st);
    uint32_t transition = DEFAULT_TRANSITION_MS;
    const char *err = NULL;

    const cJSON *on = cJSON_GetObjectItem(j, "on");
    if (on) {
        if (!cJSON_IsBool(on)) {
            err = "invalid_value";
        } else {
            st.on = cJSON_IsTrue(on);
        }
    }
    const cJSON *br = cJSON_GetObjectItem(j, "brightness");
    if (!err && br) {
        if (!cJSON_IsNumber(br) || br->valuedouble < 0 || br->valuedouble > 100) {
            err = "invalid_value";
        } else {
            st.brightness = (uint8_t)br->valuedouble;
        }
    }
    const cJSON *tr = cJSON_GetObjectItem(j, "transition_ms");
    if (!err && tr) {
        if (!cJSON_IsNumber(tr) || tr->valuedouble < 0 || tr->valuedouble > 10000) {
            err = "invalid_value";
        } else {
            transition = (uint32_t)tr->valuedouble;
        }
    }
    const cJSON *fx = cJSON_GetObjectItem(j, "effect");
    if (!err && fx) {
        if (!cJSON_IsObject(fx)) {
            err = "invalid_value";
        } else {
            err = effect_from_json(fx, &st.effect, lk_config_get().chain);
        }
    }
    cJSON_Delete(j);

    if (err) {
        return send_err(req, "400 Bad Request", err, "invalid state");
    }
    lk_led_set(&st, transition);
    return send_json(req, state_to_json());
}

static esp_err_t config_get(httpd_req_t *req)
{
    return send_json(req, config_to_json());
}

static bool copy_str(const cJSON *j, char *dst, size_t cap, size_t min_len)
{
    if (!cJSON_IsString(j)) {
        return false;
    }
    size_t l = strlen(j->valuestring);
    if (l < min_len || l >= cap) {
        return false;
    }
    strlcpy(dst, j->valuestring, cap);
    return true;
}

static bool get_range(const cJSON *j, int lo, int hi, uint16_t *out)
{
    if (!cJSON_IsNumber(j) || j->valuedouble < lo || j->valuedouble > hi) {
        return false;
    }
    *out = (uint16_t)j->valuedouble;
    return true;
}

static esp_err_t config_put(httpd_req_t *req)
{
    char buf[MAX_BODY];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    cJSON *j = parse_body(req, buf, len);
    if (!j) {
        return ESP_OK;
    }

    lk_config_t c = lk_config_get();
    lk_chain_t old_chain = c.chain;
    bool ok = true;
    const cJSON *v;

    if ((v = cJSON_GetObjectItem(j, "name"))) ok &= copy_str(v, c.name, sizeof(c.name), 1);
    if ((v = cJSON_GetObjectItem(j, "group"))) ok &= copy_str(v, c.group, sizeof(c.group), 0);
    if ((v = cJSON_GetObjectItem(j, "tz"))) ok &= copy_str(v, c.tz, sizeof(c.tz), 1);
    if ((v = cJSON_GetObjectItem(j, "chain"))) {
        ok &= cJSON_IsString(v) && lk_chain_from_str(v->valuestring, &c.chain);
    }
    if ((v = cJSON_GetObjectItem(j, "low_mv"))) ok &= get_range(v, 2100, 2600, &c.low_mv);
    if ((v = cJSON_GetObjectItem(j, "cutoff_mv"))) ok &= get_range(v, 1900, 2400, &c.cutoff_mv);
    uint16_t cap = lk_battery_capacity();
    if ((v = cJSON_GetObjectItem(j, "capacity_mah"))) ok &= get_range(v, 500, 3000, &cap);
    cJSON_Delete(j);

    if (!ok || c.cutoff_mv >= c.low_mv) {
        return send_err(req, "400 Bad Request", "invalid_value", "invalid config");
    }
    if (cap != lk_battery_capacity() && lk_battery_set_capacity(cap) != ESP_OK) {
        return send_err(req, "500 Internal Server Error", "internal", "save failed");
    }
    if (lk_config_set(&c) != ESP_OK) {
        return send_err(req, "500 Internal Server Error", "internal", "save failed");
    }
    lk_net_update_mdns();
    if (c.chain != old_chain) {
        lk_led_reconfigure();
    }
    return send_json(req, config_to_json());
}

static esp_err_t timers_get(httpd_req_t *req)
{
    return send_json(req, timers_to_json());
}

static esp_err_t timers_put(httpd_req_t *req)
{
    char buf[MAX_BODY];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    cJSON *j = parse_body(req, buf, len);
    if (!j) {
        return ESP_OK;
    }

    lk_timer_t t[LK_TIMERS_MAX] = {0};
    int n = 0;
    bool ok = true;
    lk_chain_t chain = lk_config_get().chain;
    const cJSON *arr = cJSON_GetObjectItem(j, "timers");
    if (!cJSON_IsArray(arr) || cJSON_GetArraySize(arr) > LK_TIMERS_MAX) {
        ok = false;
    } else {
        const cJSON *e;
        cJSON_ArrayForEach(e, arr) {
            lk_timer_t *x = &t[n];
            const cJSON *en = cJSON_GetObjectItem(e, "enabled");
            x->enabled = !cJSON_IsBool(en) || cJSON_IsTrue(en);

            const cJSON *days = cJSON_GetObjectItem(e, "days");
            if (!cJSON_IsArray(days)) {
                ok = false;
                break;
            }
            const cJSON *d;
            cJSON_ArrayForEach(d, days) {
                if (!cJSON_IsNumber(d) || d->valueint < 1 || d->valueint > 7) {
                    ok = false;
                    break;
                }
                x->days |= (uint8_t)(1 << (d->valueint - 1));
            }

            const cJSON *on = cJSON_GetObjectItem(e, "on");
            const cJSON *off = cJSON_GetObjectItem(e, "off");
            ok &= cJSON_IsString(on) && parse_hhmm(on->valuestring, &x->on_min);
            ok &= cJSON_IsString(off) && parse_hhmm(off->valuestring, &x->off_min);

            const cJSON *br = cJSON_GetObjectItem(e, "brightness");
            if (cJSON_IsNumber(br) && br->valuedouble >= 1 && br->valuedouble <= 100) {
                x->brightness = (uint8_t)br->valuedouble;
            } else {
                ok = false;
            }

            const cJSON *fx = cJSON_GetObjectItem(e, "effect");
            if (cJSON_IsObject(fx)) {
                ok &= effect_from_json(fx, &x->effect, chain) == NULL;
            } else {
                x->effect.type = LK_FX_STATIC;
                x->effect.period_ms = lk_fx_default_period(LK_FX_STATIC);
            }
            if (!ok) {
                break;
            }
            n++;
        }
    }
    cJSON_Delete(j);

    if (!ok) {
        return send_err(req, "400 Bad Request", "invalid_value", "invalid timers");
    }
    if (lk_timers_set(t, n) != ESP_OK) {
        return send_err(req, "500 Internal Server Error", "internal", "save failed");
    }
    return send_json(req, timers_to_json());
}

static esp_err_t identify_post(httpd_req_t *req)
{
    char buf[64];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    lk_led_identify();
    return send_ok(req);
}

static esp_err_t pair_post(httpd_req_t *req)
{
    char buf[256];
    if (req->content_len >= sizeof(buf)) {
        return send_err(req, "413 Payload Too Large", "too_large", "body too large");
    }
    size_t got = 0;
    while (got < req->content_len) {
        int r = httpd_req_recv(req, buf + got, req->content_len - got);
        if (r == HTTPD_SOCK_ERR_TIMEOUT) {
            continue;
        }
        if (r <= 0) {
            return ESP_FAIL;
        }
        got += r;
    }
    cJSON *j = parse_body(req, buf, got);
    if (!j) {
        return ESP_OK;
    }
    const cJSON *key = cJSON_GetObjectItem(j, "key");
    esp_err_t err = lk_auth_pair(cJSON_IsString(key) ? key->valuestring : NULL);
    cJSON_Delete(j);

    if (err == ESP_ERR_INVALID_STATE) {
        return send_err(req, "403 Forbidden", "pairing_closed", "pairing window closed");
    }
    if (err == ESP_ERR_INVALID_ARG) {
        return send_err(req, "400 Bad Request", "invalid_value", "key must be 64 hex chars");
    }
    if (err != ESP_OK) {
        return send_err(req, "500 Internal Server Error", "internal", "save failed");
    }
    lk_led_identify();
    cJSON *o = cJSON_CreateObject();
    cJSON_AddBoolToObject(o, "paired", true);
    return send_json(req, o);
}

static esp_err_t reboot_post(httpd_req_t *req)
{
    char buf[64];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    send_ok(req);
    esp_timer_start_once(s_restart_timer, 500 * 1000);
    return ESP_OK;
}

static esp_err_t wifi_reset_post(httpd_req_t *req)
{
    char buf[64];
    size_t len;
    if (read_signed_body(req, buf, sizeof(buf), &len) != ESP_OK) {
        return ESP_OK;
    }
    send_ok(req);
    esp_timer_start_once(s_reset_timer, 500 * 1000);
    return ESP_OK;
}

static esp_err_t ota_post(httpd_req_t *req)
{
    if (req->content_len == 0) {
        return send_err(req, "400 Bad Request", "invalid_value", "empty body");
    }
    char t[24] = {0}, sig[72] = {0};
    bool has_t = httpd_req_get_hdr_value_str(req, "X-LK-Time", t, sizeof(t)) == ESP_OK;
    bool has_sig = httpd_req_get_hdr_value_str(req, "X-LK-Sig", sig, sizeof(sig)) == ESP_OK;

    lk_auth_req_t a;
    lk_auth_begin_t ar = lk_auth_begin(&a, "POST", req->uri, has_t ? t : NULL);
    if (ar == LK_AUTH_FAIL) {
        return send_err(req, "401 Unauthorized", "unauthorized", "missing header or time out of window");
    }

    const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
    esp_ota_handle_t h;
    if (!part || esp_ota_begin(part, OTA_WITH_SEQUENTIAL_WRITES, &h) != ESP_OK) {
        lk_auth_finish(&a, NULL);
        return send_err(req, "500 Internal Server Error", "internal", "ota begin failed");
    }

    esp_pm_lock_acquire(s_lock_nosleep);
    esp_pm_lock_acquire(s_lock_cpu);
    char *buf = malloc(OTA_CHUNK);
    bool ok = buf != NULL;
    size_t remaining = req->content_len;
    ESP_LOGI(TAG, "OTA: %u Bytes", (unsigned)remaining);
    while (ok && remaining > 0) {
        int r = httpd_req_recv(req, buf, remaining < OTA_CHUNK ? remaining : OTA_CHUNK);
        if (r == HTTPD_SOCK_ERR_TIMEOUT) {
            continue;
        }
        if (r <= 0) {
            ok = false;
            break;
        }
        lk_auth_update(&a, buf, r);
        if (esp_ota_write(h, buf, r) != ESP_OK) {
            ok = false;
            break;
        }
        remaining -= r;
    }
    free(buf);
    esp_pm_lock_release(s_lock_cpu);
    esp_pm_lock_release(s_lock_nosleep);

    if (!ok) {
        esp_ota_abort(h);
        lk_auth_finish(&a, NULL);
        return send_err(req, "400 Bad Request", "invalid_value", "upload failed");
    }
    if (ar == LK_AUTH_CHECK && !lk_auth_finish(&a, has_sig ? sig : NULL)) {
        esp_ota_abort(h);
        return send_err(req, "401 Unauthorized", "unauthorized", "bad signature");
    }
    if (esp_ota_end(h) != ESP_OK) {
        return send_err(req, "400 Bad Request", "invalid_value", "invalid image");
    }
    if (esp_ota_set_boot_partition(part) != ESP_OK) {
        return send_err(req, "500 Internal Server Error", "internal", "set boot failed");
    }
    ESP_LOGI(TAG, "OTA erfolgreich, Neustart");
    cJSON *o = cJSON_CreateObject();
    cJSON_AddBoolToObject(o, "ok", true);
    cJSON_AddBoolToObject(o, "reboot", true);
    send_json(req, o);
    esp_timer_start_once(s_restart_timer, 500 * 1000);
    return ESP_OK;
}

/* ---------- Start ---------- */

esp_err_t lk_api_start(void)
{
    esp_timer_create_args_t rt = {.callback = restart_cb, .name = "api_rst"};
    ESP_ERROR_CHECK(esp_timer_create(&rt, &s_restart_timer));
    esp_timer_create_args_t ft = {.callback = reset_cb, .name = "api_fr"};
    ESP_ERROR_CHECK(esp_timer_create(&ft, &s_reset_timer));
    ESP_ERROR_CHECK(esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "ota", &s_lock_nosleep));
    ESP_ERROR_CHECK(esp_pm_lock_create(ESP_PM_CPU_FREQ_MAX, 0, "ota_cpu", &s_lock_cpu));

    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.max_uri_handlers = 16;
    cfg.stack_size = 8192; /* MAX_BODY liegt auf dem Stack */
    cfg.lru_purge_enable = true;

    httpd_handle_t srv = NULL;
    esp_err_t err = httpd_start(&srv, &cfg);
    if (err != ESP_OK) {
        return err;
    }

    const httpd_uri_t uris[] = {
        {.uri = "/api/v1/info", .method = HTTP_GET, .handler = info_get},
        {.uri = "/api/v1/state", .method = HTTP_GET, .handler = state_get},
        {.uri = "/api/v1/state", .method = HTTP_POST, .handler = state_post},
        {.uri = "/api/v1/config", .method = HTTP_GET, .handler = config_get},
        {.uri = "/api/v1/config", .method = HTTP_PUT, .handler = config_put},
        {.uri = "/api/v1/timers", .method = HTTP_GET, .handler = timers_get},
        {.uri = "/api/v1/timers", .method = HTTP_PUT, .handler = timers_put},
        {.uri = "/api/v1/identify", .method = HTTP_POST, .handler = identify_post},
        {.uri = "/api/v1/pair", .method = HTTP_POST, .handler = pair_post},
        {.uri = "/api/v1/reboot", .method = HTTP_POST, .handler = reboot_post},
        {.uri = "/api/v1/wifi/reset", .method = HTTP_POST, .handler = wifi_reset_post},
        {.uri = "/api/v1/ota", .method = HTTP_POST, .handler = ota_post},
    };
    for (size_t i = 0; i < sizeof(uris) / sizeof(uris[0]); i++) {
        httpd_register_uri_handler(srv, &uris[i]);
    }
    ESP_LOGI(TAG, "API bereit auf Port %d", cfg.server_port);
    return ESP_OK;
}

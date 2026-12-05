#include "lk_timers.h"

#include <string.h>
#include <time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "lk_config.h"
#include "lk_net.h"
#include "lk_util.h"

static const char *TAG = "lk_timers";

#define STORE_VERSION 1

typedef struct {
    uint8_t version;
    uint8_t n;
    lk_timer_t t[LK_TIMERS_MAX];
} stored_t;

static lk_timer_t s_t[LK_TIMERS_MAX];
static int s_n;
static SemaphoreHandle_t s_mtx;

static bool day_set(uint8_t days, int wd)
{
    return (days >> wd) & 1;
}

static void turn_on(const lk_timer_t *t, int64_t minute_start_ms)
{
    lk_led_state_t st;
    lk_led_get(&st);
    st.on = true;
    st.brightness = t->brightness;
    st.effect = t->effect;
    /* Volle Minute als Startpunkt -> mehrere Ketten laufen synchron */
    st.effect.start_ms = minute_start_ms;
    lk_led_set(&st, 2000);
}

static void turn_off(void)
{
    lk_led_state_t st;
    lk_led_get(&st);
    st.on = false;
    lk_led_set(&st, 2000);
}

/* Liegt (minute, wd) im Fenster des Timers? */
static bool in_window(const lk_timer_t *t, int minute, int wd)
{
    int prev = (wd + 6) % 7;
    if (t->off_min > t->on_min) {
        return day_set(t->days, wd) && minute >= t->on_min && minute < t->off_min;
    }
    /* über Mitternacht (oder off == on: 24 h) */
    return (day_set(t->days, wd) && minute >= t->on_min) ||
           (day_set(t->days, prev) && minute < t->off_min);
}

static void evaluate(int minute, int wd, int64_t minute_start_ms, bool at_boot)
{
    lk_timer_t t[LK_TIMERS_MAX];
    int n = lk_timers_get(t);
    int prev = (wd + 6) % 7;

    for (int i = 0; i < n; i++) {
        if (!t[i].enabled) {
            continue;
        }
        if (at_boot) {
            if (in_window(&t[i], minute, wd)) {
                ESP_LOGI(TAG, "Timer %d: Fenster aktiv beim Start", i);
                turn_on(&t[i], minute_start_ms);
            }
            continue;
        }
        if (minute == t[i].on_min && day_set(t[i].days, wd)) {
            ESP_LOGI(TAG, "Timer %d: an", i);
            turn_on(&t[i], minute_start_ms);
        }
        if (minute == t[i].off_min) {
            bool same_day = t[i].off_min > t[i].on_min;
            if (day_set(t[i].days, same_day ? wd : prev)) {
                ESP_LOGI(TAG, "Timer %d: aus", i);
                turn_off();
            }
        }
    }
}

static void timer_task(void *arg)
{
    bool booted = false;
    int last_minute = -1;
    for (;;) {
        if (!lk_net_time_synced()) {
            vTaskDelay(pdMS_TO_TICKS(10000));
            continue;
        }
        int64_t now_ms = lk_now_ms();
        time_t now = (time_t)(now_ms / 1000);
        struct tm tm;
        localtime_r(&now, &tm);
        int minute = tm.tm_hour * 60 + tm.tm_min;
        int wd = (tm.tm_wday + 6) % 7; /* 0 = Montag */
        int64_t minute_start_ms = (now_ms / 60000) * 60000;

        if (!booted) {
            evaluate(minute, wd, minute_start_ms, true);
            booted = true;
        } else if (minute != last_minute) {
            evaluate(minute, wd, minute_start_ms, false);
        }
        last_minute = minute;

        /* bis kurz nach der nächsten vollen Minute schlafen */
        int64_t next = minute_start_ms + 60000 + 200;
        int64_t wait = next - lk_now_ms();
        if (wait < 100) {
            wait = 100;
        }
        vTaskDelay(pdMS_TO_TICKS((uint32_t)wait));
    }
}

esp_err_t lk_timers_init(void)
{
    s_mtx = xSemaphoreCreateMutex();
    stored_t st;
    if (lk_nvs_get_blob("timers", &st, sizeof(st)) == ESP_OK && st.version == STORE_VERSION &&
        st.n <= LK_TIMERS_MAX) {
        memcpy(s_t, st.t, sizeof(s_t));
        s_n = st.n;
    }
    ESP_LOGI(TAG, "%d Timer geladen", s_n);
    if (xTaskCreate(timer_task, "lk_timers", 3072, NULL, 4, NULL) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

int lk_timers_get(lk_timer_t *out)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    memcpy(out, s_t, sizeof(s_t));
    int n = s_n;
    xSemaphoreGive(s_mtx);
    return n;
}

esp_err_t lk_timers_set(const lk_timer_t *t, int n)
{
    if (n < 0 || n > LK_TIMERS_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    stored_t st = {.version = STORE_VERSION, .n = (uint8_t)n};
    memcpy(st.t, t, sizeof(lk_timer_t) * n);

    xSemaphoreTake(s_mtx, portMAX_DELAY);
    memset(s_t, 0, sizeof(s_t));
    memcpy(s_t, t, sizeof(lk_timer_t) * n);
    s_n = n;
    xSemaphoreGive(s_mtx);

    return lk_nvs_set_blob("timers", &st, sizeof(st));
}

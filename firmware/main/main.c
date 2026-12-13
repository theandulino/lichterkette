/*
 * Lichterkette – ESP32-C6 Firmware
 *
 * Versorgung: 2x NiMH AA -> Boost 3,3 V (TPS613221A) -> ESP32-C6 + DRV8837 -> LED-Kette
 * Laden:      USB-C 5 V -> LTC4060 (eigenständig, -dV/Timer/NTC)
 * Steuerung:  lokale HTTP/JSON-API im WLAN (docs/api.md), mDNS "_lichter._tcp"
 */
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_sleep.h"
#include "nvs_flash.h"
#include "lk_api.h"
#include "lk_auth.h"
#include "lk_battery.h"
#include "lk_button.h"
#include "lk_config.h"
#include "lk_led.h"
#include "lk_net.h"
#include "lk_timers.h"
#include "lk_util.h"

static const char *TAG = "main";

#define SUPERVISOR_PERIOD_MS 20000
#define CRITICAL_COUNT       3
#define LOW_LIMIT            0.3f

static void soft_off(void);

static void on_button(lk_btn_event_t ev)
{
    lk_led_state_t st;
    lk_led_get(&st);

    switch (ev) {
    case LK_BTN_SHORT:
        st.on = !st.on;
        if (st.on && st.brightness == 0) {
            st.brightness = 50;
        }
        lk_led_set(&st, 400);
        break;

    case LK_BTN_DOUBLE: {
        lk_battery_status_t b;
        lk_battery_get(&b);
        int n = (b.pct + 19) / 20; /* 1-5 */
        lk_led_show_level(n < 1 ? 1 : n);
        break;
    }

    case LK_BTN_LONG: {
        bool anti = lk_config_get().chain == LK_CHAIN_ANTIPARALLEL;
        lk_fx_type_t next = (lk_fx_type_t)((st.effect.type + 1) % LK_FX_COUNT);
        if (next == LK_FX_ALTERNATE && !anti) {
            next = LK_FX_STATIC;
        }
        st.on = true;
        st.effect.type = next;
        st.effect.period_ms = lk_fx_default_period(next);
        st.effect.start_ms = lk_now_ms();
        lk_led_set(&st, 400);
        break;
    }

    case LK_BTN_TRIPLE:
        lk_auth_open_pairing(300);
        lk_led_identify();
        break;

    case LK_BTN_HOLD3:
        soft_off();
        break;

    case LK_BTN_HOLD10:
        lk_led_identify();
        vTaskDelay(pdMS_TO_TICKS(1800));
        lk_net_factory_reset();
        break;
    }
}

/*
 * Deep-Sleep (ca. 60 µA inkl. Buck-Boost). Ersetzt den Hauptschalter.
 * wake_mask: LP-GPIOs, die low werden müssen, um aufzuwecken.
 * nSLEEP des DRV8837 hat einen externen Pull-down, CHG_DIS ebenso (Laden bleibt möglich).
 */
static void deep_sleep(uint64_t wake_mask)
{
    lk_led_state_t st;
    lk_led_get(&st);
    st.on = false;
    lk_led_set(&st, 0);
    lk_battery_save();
    vTaskDelay(pdMS_TO_TICKS(200));
#if CONFIG_IDF_TARGET_ESP32
    /* klassischer ESP32: nur ALL_LOW/ANY_HIGH; bei genau einem Pin ist ALL_LOW dasselbe */
    esp_sleep_enable_ext1_wakeup_io(wake_mask, ESP_EXT1_WAKEUP_ALL_LOW);
#else
    esp_sleep_enable_ext1_wakeup_io(wake_mask, ESP_EXT1_WAKEUP_ANY_LOW);
#endif
    esp_deep_sleep_start();
}

static void soft_off(void)
{
    ESP_LOGI(TAG, "Aus (Deep-Sleep), Taster weckt auf");
    lk_led_show_level(1);
    vTaskDelay(pdMS_TO_TICKS(900));
    deep_sleep(1ULL << CONFIG_LK_PIN_BUTTON);
}

static void enter_cutoff_sleep(void)
{
    ESP_LOGW(TAG, "Akku leer: Deep-Sleep bis USB eingesteckt wird");
    deep_sleep(1ULL << CONFIG_LK_PIN_ACP);
}

static void supervisor_task(void *arg)
{
    int critical = 0;
    for (;;) {
        lk_battery_status_t b;
        lk_battery_update(lk_led_load_fraction(), &b);
        lk_led_set_limit(b.low ? LOW_LIMIT : 1.0f);

        critical = b.critical ? critical + 1 : 0;
        if (critical >= CRITICAL_COUNT) {
            enter_cutoff_sleep();
        }
        vTaskDelay(pdMS_TO_TICKS(SUPERVISOR_PERIOD_MS));
    }
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_pm_config_t pm = {
        .max_freq_mhz = 160,
        .min_freq_mhz = 40,
        .light_sleep_enable = true,
    };
    err = esp_pm_configure(&pm);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "Power-Management nicht aktiv: %s", esp_err_to_name(err));
    }

    lk_config_init();
    lk_auth_init();
    ESP_ERROR_CHECK(lk_led_init());
    ESP_ERROR_CHECK(lk_battery_init());
    ESP_ERROR_CHECK(lk_button_init(on_button));
    ESP_ERROR_CHECK(lk_timers_init());
    ESP_ERROR_CHECK(lk_net_start());
    ESP_ERROR_CHECK(lk_api_start());

    /* Mit dem Taster aus "Aus" geweckt: Kette direkt einschalten */
    if (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_EXT1 &&
        (esp_sleep_get_ext1_wakeup_status() & (1ULL << CONFIG_LK_PIN_BUTTON))) {
        lk_led_state_t st;
        lk_led_get(&st);
        st.on = true;
        lk_led_set(&st, 600);
    }

    xTaskCreate(supervisor_task, "lk_super", 3072, NULL, 3, NULL);
    ESP_LOGI(TAG, "Lichterkette %s gestartet", lk_device_id());
}

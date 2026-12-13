/*
 * Akku: 2x NiMH AA in Reihe (Originalfach), Laden mit LTC4060 (eigenständig).
 *
 *   VSW --[1M]--+--[1M]-- GND        +100 nF an der Mitte
 *               +-- ADC (CONFIG_LK_PIN_VBAT_ADC)
 *   LTC4060 ~ACP  -- GPIO (Pull-up 100k): low = USB-Spannung vorhanden
 *   LTC4060 ~CHRG -- GPIO (Pull-up 100k): low = lädt
 *   CHG_DIS       -- GPIO -> 2N7002 -> LTC4060 ~SHDN: high = Laden abbrechen
 *
 * Bei nur 400 mA (ca. C/5) ist die -dV-Erkennung des LTC4060 bei NiMH nicht immer
 * zuverlässig. Deshalb bricht die Firmware zusätzlich ab, wenn mehr als
 * 140 % der fehlenden Ladung + 10 % nachgeladen wurden. Der Timer des LTC4060
 * (5,4 h) und der NTC bleiben als Hardware-Absicherung.
 *
 * Akkustand: Die NiMH-Entladekurve ist sehr flach, die Spannung allein taugt nur
 * grob. Deshalb zählt die Firmware die entnommene bzw. geladene Ladung (Software-
 * Coulomb-Zähler aus LED-Tastverhältnis, Grundverbrauch und Ladestrom) und
 * gleicht nur langsam mit der Spannung ab. Am stärksten in den steilen Bereichen
 * (fast leer / fast voll).
 */
#include "lk_battery.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "driver/gpio.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include <math.h>
#include "lk_config.h"

static const char *TAG = "lk_battery";

#define BOOST_EFF      0.85f
#define CHARGE_EFF     0.80f /* NiMH: ca. 80 % der Ladung landen im Akku */
#define V_OUT          3.3f
#define NVS_SAVE_S     1800
#define CAP_MAH        s_cap

static float s_cap = (float)CONFIG_LK_BAT_CAPACITY_MAH;

static adc_oneshot_unit_handle_t s_adc;
static adc_channel_t s_ch;
static adc_cali_handle_t s_cali;
static bool s_cali_ok;
static float s_mv_filt;
static lk_battery_status_t s_last;
static SemaphoreHandle_t s_mtx;

/* Coulomb-Zähler; überlebt Deep-Sleep im RTC-RAM */
static RTC_DATA_ATTR float s_mah = -1.0f;
static int64_t s_last_us;
static int64_t s_last_save_us;
static bool s_was_charging;
static float s_v_bat = 2.4f;

/* Ladesitzung (zusätzliche Abschaltung durch die Firmware) */
static bool s_chg_session;
static float s_chg_added_mah;
static float s_chg_limit_mah;

/* Ruhespannung 2 NiMH-Zellen (mV) -> %. Sehr flach, daher nur grob. */
static const struct {
    uint16_t mv;
    uint8_t pct;
} CURVE[] = {
    {2760, 100}, {2700, 95}, {2660, 90}, {2620, 80}, {2590, 70}, {2560, 60},
    {2530, 50},  {2500, 40}, {2470, 30}, {2440, 20}, {2380, 10}, {2300, 5},
    {2100, 0},
};
#define CURVE_N (sizeof(CURVE) / sizeof(CURVE[0]))

static uint8_t mv_to_pct(int mv)
{
    if (mv >= CURVE[0].mv) {
        return 100;
    }
    for (size_t i = 1; i < CURVE_N; i++) {
        if (mv >= CURVE[i].mv) {
            int dmv = CURVE[i - 1].mv - CURVE[i].mv;
            int dp = CURVE[i - 1].pct - CURVE[i].pct;
            return (uint8_t)(CURVE[i].pct + (mv - CURVE[i].mv) * dp / dmv);
        }
    }
    return 0;
}

static int read_pin_mv(void)
{
#if CONFIG_LK_DEV_FAKE_VBAT_MV > 0
    return CONFIG_LK_DEV_FAKE_VBAT_MV * 1000 / CONFIG_LK_VBAT_DIVIDER_X1000;
#endif
    int sum = 0, n = 0;
    for (int i = 0; i < 8; i++) {
        int raw;
        if (adc_oneshot_read(s_adc, s_ch, &raw) == ESP_OK) {
            sum += raw;
            n++;
        }
    }
    if (n == 0) {
        return 0;
    }
    int raw = sum / n;
    int mv = 0;
    if (s_cali_ok) {
        adc_cali_raw_to_voltage(s_cali, raw, &mv);
    } else {
        mv = raw * 3100 / 4095; /* grobe Näherung für 12 dB */
    }
    return mv;
}

static void save_gauge(void)
{
    uint16_t v = (uint16_t)(s_mah < 0 ? 0 : s_mah);
    lk_nvs_set_blob("gauge", &v, sizeof(v));
}

esp_err_t lk_battery_init(void)
{
    s_mtx = xSemaphoreCreateMutex();

    adc_unit_t unit;
    ESP_ERROR_CHECK(adc_oneshot_io_to_channel(CONFIG_LK_PIN_VBAT_ADC, &unit, &s_ch));
    adc_oneshot_unit_init_cfg_t ucfg = {.unit_id = unit};
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&ucfg, &s_adc));
    adc_oneshot_chan_cfg_t ccfg = {.atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT};
    ESP_ERROR_CHECK(adc_oneshot_config_channel(s_adc, s_ch, &ccfg));

#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED
    adc_cali_curve_fitting_config_t cc = {
        .unit_id = unit,
        .chan = s_ch,
        .atten = ADC_ATTEN_DB_12,
        .bitwidth = ADC_BITWIDTH_DEFAULT,
    };
    s_cali_ok = adc_cali_create_scheme_curve_fitting(&cc, &s_cali) == ESP_OK;
#endif
    if (!s_cali_ok) {
        ESP_LOGW(TAG, "keine ADC-Kalibrierung, Werte ungenau");
    }

    gpio_config_t in = {
        .pin_bit_mask = (1ULL << CONFIG_LK_PIN_ACP) | (1ULL << CONFIG_LK_PIN_CHRG),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE, /* zusätzlich zu den externen 100k */
    };
    ESP_ERROR_CHECK(gpio_config(&in));

    gpio_config_t dis = {
        .pin_bit_mask = 1ULL << CONFIG_LK_PIN_CHG_DIS,
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&dis));
    gpio_set_level(CONFIG_LK_PIN_CHG_DIS, 0);
    gpio_sleep_sel_dis(CONFIG_LK_PIN_CHG_DIS);

    uint16_t cap;
    if (lk_nvs_get_blob("cap", &cap, sizeof(cap)) == ESP_OK && cap >= 500 && cap <= 3000) {
        s_cap = cap;
    }

    /* Startwert des Zählers: RTC-RAM (nach Deep-Sleep) > NVS > Spannung */
    int mv = read_pin_mv() * CONFIG_LK_VBAT_DIVIDER_X1000 / 1000;
    float v_mah = mv_to_pct(mv) / 100.0f * CAP_MAH;
    if (s_mah < 0) {
        uint16_t stored;
        if (lk_nvs_get_blob("gauge", &stored, sizeof(stored)) == ESP_OK) {
            s_mah = stored;
            /* Akkus getauscht? Dann der Spannung glauben. */
            if (s_mah - v_mah > 0.25f * CAP_MAH || v_mah - s_mah > 0.25f * CAP_MAH) {
                ESP_LOGI(TAG, "gespeicherter Stand passt nicht zur Spannung, nutze Spannung");
                s_mah = v_mah;
            }
        } else {
            s_mah = v_mah;
        }
    }
    s_last_us = esp_timer_get_time();
    s_last_save_us = s_last_us;

    lk_battery_status_t st;
    lk_battery_update(0.0f, &st);
    ESP_LOGI(TAG, "Akku %u mV (%u %%), USB=%d", st.mv, st.pct, st.usb);
    return ESP_OK;
}

void lk_battery_update(float load, lk_battery_status_t *out)
{
    int mv = read_pin_mv() * CONFIG_LK_VBAT_DIVIDER_X1000 / 1000;
    bool usb = gpio_get_level(CONFIG_LK_PIN_ACP) == 0;
    bool charging = usb && gpio_get_level(CONFIG_LK_PIN_CHRG) == 0;

    xSemaphoreTake(s_mtx, portMAX_DELAY);
    int64_t now = esp_timer_get_time();
    float dt_h = (float)(now - s_last_us) / 3.6e9f;
    s_last_us = now;

    if (!usb) {
        mv += (int)(load * CONFIG_LK_VBAT_LOAD_COMP_MV);
    }
    if (s_mv_filt <= 0.0f || usb != s_last.usb) {
        s_mv_filt = (float)mv; /* Sprung bei USB an/aus */
    } else {
        s_mv_filt += 0.3f * ((float)mv - s_mv_filt);
    }
    float v_bat = s_mv_filt > 1500.0f ? s_mv_filt / 1000.0f : 2.4f;
    if (!usb) {
        s_v_bat = v_bat; /* Ladespannung taugt nicht für die Laufzeit-Schätzung */
    }

    /* --- Ladesitzung: zusätzliche Abschaltung --- */
    if (charging && !s_chg_session) {
        s_chg_session = true;
        s_chg_added_mah = 0.0f;
        s_chg_limit_mah = (CAP_MAH - s_mah) * 1.4f + 0.1f * CAP_MAH;
        ESP_LOGI(TAG, "Laden gestartet, Limit %.0f mAh", s_chg_limit_mah);
    }
    if (charging) {
        s_chg_added_mah += CONFIG_LK_CHG_CURRENT_MA * dt_h;
        if (s_chg_added_mah > s_chg_limit_mah) {
            ESP_LOGW(TAG, "Ladelimit erreicht, breche Laden ab");
            gpio_set_level(CONFIG_LK_PIN_CHG_DIS, 1);
        }
    }
    if (!usb && s_chg_session) {
        s_chg_session = false;
        gpio_set_level(CONFIG_LK_PIN_CHG_DIS, 0);
    }

    /* --- Coulomb-Zähler --- */
    if (charging) {
        s_mah += CONFIG_LK_CHG_CURRENT_MA * CHARGE_EFF * dt_h;
        if (s_mah > 0.99f * CAP_MAH) {
            s_mah = 0.99f * CAP_MAH; /* 100 % erst, wenn der LTC4060 fertig meldet */
        }
    } else if (usb && s_was_charging) {
        s_mah = CAP_MAH; /* Laden regulär beendet */
        ESP_LOGI(TAG, "Laden beendet: 100 %%");
    } else if (!usb) {
        float i_out = CONFIG_LK_BASE_CURRENT_MA_X10 / 10.0f + load * CONFIG_LK_LED_CURRENT_MA;
        float i_bat = i_out * V_OUT / (v_bat * BOOST_EFF);
        s_mah -= i_bat * dt_h;

        /* Langsamer Abgleich mit der Spannung, stärker in den steilen Bereichen */
        float v_pct = mv_to_pct((int)s_mv_filt);
        float w = (v_pct < 20.0f || v_pct > 95.0f) ? 0.02f : 0.002f;
        s_mah += w * (v_pct / 100.0f * CAP_MAH - s_mah);
    }
    s_was_charging = charging;
    if (s_mah < 0) s_mah = 0;
    if (s_mah > CAP_MAH) s_mah = CAP_MAH;

    if (now - s_last_save_us > (int64_t)NVS_SAVE_S * 1000000) {
        s_last_save_us = now;
        save_gauge();
    }

    lk_config_t cfg = lk_config_get();
    lk_battery_status_t st = {0};
    st.mv = (uint16_t)s_mv_filt;
    st.pct = (uint8_t)(s_mah / CAP_MAH * 100.0f + 0.5f);
    st.usb = usb;
    st.charging = charging;
    st.full = usb && !charging && st.pct >= 99;
    st.low = !usb && st.mv < cfg.low_mv;
    st.critical = !usb && st.mv < cfg.cutoff_mv;
    s_last = st;
    xSemaphoreGive(s_mtx);

    if (out) {
        *out = st;
    }
}

void lk_battery_get(lk_battery_status_t *out)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    *out = s_last;
    xSemaphoreGive(s_mtx);
}

void lk_battery_save(void)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    save_gauge();
    xSemaphoreGive(s_mtx);
}

/* Strom aus dem Akku (mA) bei mittlerem LED-Tastverhältnis load */
static float bat_current(float load)
{
    float i_out = CONFIG_LK_BASE_CURRENT_MA_X10 / 10.0f + load * CONFIG_LK_LED_CURRENT_MA;
    return i_out * V_OUT / (s_v_bat * BOOST_EFF);
}

static int32_t minutes(float mah, float ma)
{
    return ma > 0.01f ? (int32_t)(mah / ma * 60.0f + 0.5f) : -1;
}

void lk_battery_estimate(float load, float load_max, lk_battery_estimate_t *out)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    lk_battery_status_t st = s_last;
    float mah = s_mah < 0 ? 0 : s_mah;
    out->mah = (uint16_t)(mah + 0.5f);
    out->capacity_mah = (uint16_t)s_cap;
    out->runtime_min = minutes(mah, bat_current(load));
    out->runtime_max_min = minutes(mah, bat_current(load_max));
    out->runtime_off_min = minutes(mah, bat_current(0.0f));
    if (st.charging) {
        out->ma = CONFIG_LK_CHG_CURRENT_MA;
        /* Der LTC4060 beendet bei -dV, also etwa bei voller Kapazität */
        out->charge_min = minutes(s_cap - mah, CONFIG_LK_CHG_CURRENT_MA * CHARGE_EFF);
    } else {
        out->ma = st.usb ? 0 : (int16_t)-lroundf(bat_current(load));
        out->charge_min = -1;
    }
    xSemaphoreGive(s_mtx);
}

uint16_t lk_battery_capacity(void)
{
    return (uint16_t)s_cap;
}

esp_err_t lk_battery_set_capacity(uint16_t mah)
{
    if (mah < 500 || mah > 3000) {
        return ESP_ERR_INVALID_ARG;
    }
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    float frac = s_cap > 0 ? s_mah / s_cap : 0.5f;
    s_cap = mah;
    s_mah = frac * s_cap; /* Prozentwert bleibt gleich */
    save_gauge();
    xSemaphoreGive(s_mtx);
    return lk_nvs_set_blob("cap", &mah, sizeof(mah));
}

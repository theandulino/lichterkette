/*
 * Akku: 2x NiMH AA in Reihe (Originalfach).
 *
 *   VBAT --[1M]--+--[1M]-- GND        +100 nF an der Mitte (filtert auch die Last-Spitzen)
 *                +-- ADC (CONFIG_LK_PIN_VBAT_ADC)
 *   VBUS --[100k]--+--[100k]-- GND
 *                  +-- GPIO (CONFIG_LK_PIN_VBUS)
 *
 * Laden: Konstantstromquelle in Hardware (ca. C/13, inhärent sicher für NiMH),
 * standardmäßig AN (Pull-down am Gate-Treiber). Die Firmware schaltet über
 * CONFIG_LK_PIN_CHG_OFF ab:
 *   - nach berechneter Ladezeit (Restkapazität * 1,4 / Ladestrom), max. LK_CHG_MAX_HOURS
 *   - oder wenn die Spannung unter Ladestrom LK_CHG_MAX_MV erreicht
 * Fällt die Firmware aus, lädt die Hardware mit C/13 weiter. Das verträgt NiMH.
 */
#include "lk_battery.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "driver/gpio.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "lk_config.h"

static const char *TAG = "lk_battery";

#define PIN_CHG_OFF      CONFIG_LK_PIN_CHG_OFF
#define CHARGE_FACTOR    1.4f /* NiMH: 140 % der entnommenen Ladung zurückladen */
#define MIN_CHARGE_S     1800

static adc_oneshot_unit_handle_t s_adc;
static adc_channel_t s_ch;
static adc_cali_handle_t s_cali;
static bool s_cali_ok;
static float s_mv_filt;
static lk_battery_status_t s_last;
static bool s_have_last;
static SemaphoreHandle_t s_mtx;

/* Ladezustand */
static bool s_usb_prev;
static bool s_chg_active;
static bool s_chg_done;
static int64_t s_chg_start_us;
static uint32_t s_chg_dur_s;
static uint8_t s_chg_start_pct;

/* Ruhespannung 2 NiMH-Zellen (mV) -> %. Die Kurve ist sehr flach, daher nur grob. */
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

static void chg_enable(bool on)
{
    gpio_set_level(PIN_CHG_OFF, on ? 0 : 1);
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

    gpio_config_t vbus = {
        .pin_bit_mask = 1ULL << CONFIG_LK_PIN_VBUS,
        .mode = GPIO_MODE_INPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&vbus));

    gpio_config_t chg = {
        .pin_bit_mask = 1ULL << PIN_CHG_OFF,
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&chg));
    chg_enable(true);
    gpio_sleep_sel_dis(PIN_CHG_OFF);

    lk_battery_status_t st;
    lk_battery_update(0.0f, &st);
    ESP_LOGI(TAG, "Akku %u mV (%u %%), USB=%d", st.mv, st.pct, st.usb);
    return ESP_OK;
}

static int read_pin_mv(void)
{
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

/* Ladesteuerung; läuft unter s_mtx. mv_raw = ungefilterte Spannung. */
static void charge_step(bool usb, int mv_raw)
{
    if (usb && !s_usb_prev) {
        /* Eingesteckt: Ladedauer aus der letzten Ruhemessung berechnen */
        s_chg_start_pct = s_have_last ? s_last.pct : mv_to_pct(mv_raw);
        float need_mah = (100 - s_chg_start_pct) / 100.0f * CONFIG_LK_BAT_CAPACITY_MAH * CHARGE_FACTOR;
        uint32_t dur = (uint32_t)(need_mah / CONFIG_LK_CHG_CURRENT_MA * 3600.0f);
        uint32_t max_s = CONFIG_LK_CHG_MAX_HOURS * 3600;
        s_chg_dur_s = dur < MIN_CHARGE_S ? MIN_CHARGE_S : (dur > max_s ? max_s : dur);
        s_chg_start_us = esp_timer_get_time();
        s_chg_active = true;
        s_chg_done = false;
        chg_enable(true);
        ESP_LOGI(TAG, "Laden gestartet bei ca. %u %%, Dauer %lu min", s_chg_start_pct,
                 (unsigned long)(s_chg_dur_s / 60));
    } else if (!usb && s_usb_prev) {
        /* Ausgesteckt: Hardware-Standard (an) wiederherstellen, Filter neu starten */
        s_chg_active = false;
        s_chg_done = false;
        chg_enable(true);
        s_mv_filt = 0.0f;
        ESP_LOGI(TAG, "USB getrennt");
    }

    if (usb && s_chg_active) {
        uint32_t elapsed = (uint32_t)((esp_timer_get_time() - s_chg_start_us) / 1000000);
        bool timeout = elapsed >= s_chg_dur_s;
        bool overv = mv_raw >= CONFIG_LK_CHG_MAX_MV;
        if (timeout || overv) {
            chg_enable(false);
            s_chg_active = false;
            s_chg_done = true;
            ESP_LOGI(TAG, "Laden beendet (%s)", timeout ? "Zeit" : "Spannung");
        }
    }
    s_usb_prev = usb;
}

void lk_battery_update(float load, lk_battery_status_t *out)
{
    int mv = read_pin_mv() * CONFIG_LK_VBAT_DIVIDER_X1000 / 1000;
    bool usb = gpio_get_level(CONFIG_LK_PIN_VBUS) == 1;

    xSemaphoreTake(s_mtx, portMAX_DELAY);
    charge_step(usb, mv);

    if (!usb) {
        mv += (int)(load * CONFIG_LK_VBAT_LOAD_COMP_MV);
    }
    if (s_mv_filt <= 0.0f) {
        s_mv_filt = (float)mv;
    } else {
        s_mv_filt += 0.3f * ((float)mv - s_mv_filt);
    }

    lk_config_t cfg = lk_config_get();
    lk_battery_status_t st = {0};
    st.mv = (uint16_t)s_mv_filt;
    st.usb = usb;
    st.charging = usb && s_chg_active;
    st.full = usb && s_chg_done;

    if (st.charging) {
        /* Unter Ladestrom ist die Spannung erhöht: Ladestand aus der Zeit schätzen */
        uint32_t elapsed = (uint32_t)((esp_timer_get_time() - s_chg_start_us) / 1000000);
        float added = elapsed * (float)CONFIG_LK_CHG_CURRENT_MA / 3600.0f /
                      (CONFIG_LK_BAT_CAPACITY_MAH * CHARGE_FACTOR) * 100.0f;
        int pct = s_chg_start_pct + (int)added;
        st.pct = (uint8_t)(pct > 99 ? 99 : pct);
    } else if (st.full) {
        st.pct = 100;
    } else {
        st.pct = mv_to_pct(st.mv);
    }
    st.low = !usb && st.mv < cfg.low_mv;
    st.critical = !usb && st.mv < cfg.cutoff_mv;
    s_last = st;
    s_have_last = true;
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

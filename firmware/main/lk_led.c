/*
 * LED-Treiber für DRV8837 (H-Brücke) mit LEDC-PWM.
 *
 * Einfache Kette:      IN1 = PWM, IN2 = 0  -> OUT1 = +, OUT2 = -
 * Antiparallele Kette: Beide Kanäle laufen auf demselben Timer, aber zeitversetzt:
 *   Kanal A (IN1): High im Fenster [0, T/2)
 *   Kanal B (IN2): High im Fenster [T/2, T)   (hpoint = T/2)
 *   Die Fenster überlappen nie, daher polt die H-Brücke in Hardware um. Die CPU
 *   bleibt dabei unbeteiligt und kann in den Light-Sleep gehen.
 *
 * Versorgung: DRV8837 VM = geregelte 3,3 V aus dem Boost-Wandler, Vorwiderstand an
 * der Kette. Dadurch bleibt die Helligkeit über die ganze Akkuladung gleich.
 *
 * Die LEDC läuft mit RC_FAST, damit die PWM auch im Light-Sleep weiterläuft.
 * Effekte werden in Segmente zerlegt und per Hardware-Fade abgespielt.
 */
#include "lk_led.h"

#include <math.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "esp_log.h"
#include "esp_sleep.h"
#include "esp_timer.h"
#include "lk_config.h"
#include "lk_util.h"

static const char *TAG = "lk_led";

#define MODE        LEDC_LOW_SPEED_MODE
#define TIMER       LEDC_TIMER_0
#define RES         LEDC_TIMER_12_BIT
#define PERIOD      4096u            /* Zähler-Periode bei 12 Bit */
#define DUTY_SINGLE (PERIOD - 1)     /* max. Tastverhältnis einfache Kette */
#define DUTY_HALF   (PERIOD / 2 - 1) /* max. je Hälfte antiparallel */
#define HPOINT_B    (PERIOD / 2)
#define CH_A        LEDC_CHANNEL_0
#define CH_B        LEDC_CHANNEL_1
#define SEGMENTS    16
#define GAMMA       2.2f

#define PIN_IN1    CONFIG_LK_PIN_DRV_IN1
#define PIN_IN2    CONFIG_LK_PIN_DRV_IN2
#define PIN_NSLEEP CONFIG_LK_PIN_DRV_NSLEEP

typedef enum { CMD_SET, CMD_IDENTIFY, CMD_SHOW_LEVEL, CMD_REFRESH } cmd_type_t;

typedef struct {
    cmd_type_t type;
    uint32_t transition_ms;
    int n;
} cmd_t;

static QueueHandle_t s_q;
static SemaphoreHandle_t s_mtx;
static lk_led_state_t s_state = {
    .on = false,
    .brightness = 50,
    .effect = {.type = LK_FX_STATIC, .period_ms = 4000, .start_ms = 0},
};
static lk_chain_t s_chain;
static volatile float s_limit = 1.0f;
static volatile float s_load = 0.0f;

/* Nur im LED-Task verwendet */
static uint32_t s_cur_a, s_cur_b;
static int64_t s_fade_end_us;
static bool s_drv_awake;

/* ---------- Hardware ---------- */

static void drv_wake(void)
{
    if (s_drv_awake) {
        return;
    }
    /* RC_FAST im Light-Sleep anlassen, damit die PWM weiterläuft */
    esp_sleep_pd_config(ESP_PD_DOMAIN_RC_FAST, ESP_PD_OPTION_ON);
    gpio_set_level(PIN_NSLEEP, 1);
    s_drv_awake = true;
}

static void drv_sleep(void)
{
    if (!s_drv_awake) {
        return;
    }
    gpio_set_level(PIN_NSLEEP, 0);
    esp_sleep_pd_config(ESP_PD_DOMAIN_RC_FAST, ESP_PD_OPTION_OFF);
    s_drv_awake = false;
}

static void set_channel(ledc_channel_t ch, uint32_t duty, uint32_t hpoint, uint32_t fade_ms)
{
#if SOC_LEDC_SUPPORT_FADE_STOP
    ledc_fade_stop(MODE, ch);
#endif
    /* Ohne fade_stop (klassischer ESP32) wartet der Treiber, bis ein laufender Fade fertig ist */
    if (fade_ms == 0) {
        ledc_set_duty_with_hpoint(MODE, ch, duty, hpoint);
        ledc_update_duty(MODE, ch);
    } else {
        ledc_set_fade_with_time(MODE, ch, duty, (int)fade_ms);
        ledc_fade_start(MODE, ch, LEDC_FADE_NO_WAIT);
    }
}

static void apply(uint32_t da, uint32_t db, uint32_t fade_ms)
{
    if (da || db) {
        drv_wake();
    }
    set_channel(CH_A, da, 0, fade_ms);
    set_channel(CH_B, db, HPOINT_B, fade_ms);
    s_cur_a = da;
    s_cur_b = db;
    s_fade_end_us = esp_timer_get_time() + (int64_t)fade_ms * 1000;
    s_load = (float)(da + db) / (float)PERIOD;
}

/* wahrgenommene Helligkeit 0..1 -> Tastverhältnis */
static uint32_t to_duty(float perceived, uint32_t full)
{
    if (perceived <= 0.0f) {
        return 0;
    }
    float d = powf(perceived, GAMMA);
    if (d > 1.0f) {
        d = 1.0f;
    }
    uint32_t v = (uint32_t)lroundf(d * (float)full);
    return v == 0 ? 1 : v;
}

static void apply_levels(uint8_t brightness, float a, float b, uint32_t fade_ms)
{
    float base = brightness / 100.0f;
    float pa = fminf(base * a, s_limit);
    float pb = fminf(base * b, s_limit);
    if (s_chain == LK_CHAIN_SINGLE) {
        apply(to_duty(pa, DUTY_SINGLE), 0, fade_ms);
    } else {
        apply(to_duty(pa, DUTY_HALF), to_duty(pb, DUTY_HALF), fade_ms);
    }
}

/* ---------- Effekte ---------- */

static void fx_value(lk_fx_type_t type, float p, float *a, float *b)
{
    const float two_pi = 6.2831853f;
    switch (type) {
    case LK_FX_BREATHE: {
        float v = 0.08f + 0.92f * (0.5f - 0.5f * cosf(two_pi * p));
        *a = *b = v;
        break;
    }
    case LK_FX_ALTERNATE: {
        float v = 0.5f - 0.5f * cosf(two_pi * p);
        *a = v;
        *b = 1.0f - v;
        break;
    }
    case LK_FX_BLINK:
        *a = *b = (p < 0.5f) ? 1.0f : 0.0f;
        break;
    case LK_FX_STATIC:
    default:
        *a = *b = 1.0f;
        break;
    }
}

static void snapshot(lk_led_state_t *out)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    *out = s_state;
    xSemaphoreGive(s_mtx);
}

static TickType_t ms_to_ticks_min1(uint32_t ms)
{
    TickType_t t = pdMS_TO_TICKS(ms);
    return t == 0 ? 1 : t;
}

/* Setzt die Ausgänge passend zum Sollzustand und liefert die Wartezeit bis zum nächsten Schritt. */
static TickType_t render(uint32_t fade_ms)
{
    lk_led_state_t st;
    snapshot(&st);

    if (!st.on || st.brightness == 0) {
        if (!s_drv_awake) {
            return portMAX_DELAY;
        }
        if (s_cur_a == 0 && s_cur_b == 0 && esp_timer_get_time() >= s_fade_end_us) {
            drv_sleep();
            return portMAX_DELAY;
        }
        apply(0, 0, fade_ms);
        return ms_to_ticks_min1(fade_ms + 20);
    }

    if (st.effect.type == LK_FX_STATIC) {
        apply_levels(st.brightness, 1.0f, 1.0f, fade_ms);
        return portMAX_DELAY;
    }

    uint32_t period = st.effect.period_ms;
    if (period < 200) {
        period = 200;
    }
    int64_t el = lk_now_ms() - st.effect.start_ms;
    uint32_t ph = (uint32_t)(((el % period) + period) % period);
    float a, b;

    if (st.effect.type == LK_FX_BLINK) {
        uint32_t half = period / 2;
        bool first = ph < half;
        fx_value(LK_FX_BLINK, first ? 0.0f : 0.75f, &a, &b);
        apply_levels(st.brightness, a, b, 0);
        return ms_to_ticks_min1(first ? half - ph : period - ph);
    }

    /* Weiche Effekte: zum Ende des aktuellen Segments faden */
    uint32_t seg_len = period / SEGMENTS;
    uint32_t seg = ph / seg_len;
    if (seg >= SEGMENTS) {
        seg = SEGMENTS - 1;
    }
    uint32_t seg_end = (seg == SEGMENTS - 1) ? period : (seg + 1) * seg_len;
    uint32_t remain = seg_end - ph;
    if (remain < 5) {
        remain = 5;
    }
    fx_value(st.effect.type, (float)(seg_end % period) / (float)period, &a, &b);
    apply_levels(st.brightness, a, b, remain);
    return ms_to_ticks_min1(remain);
}

static void blink_pattern(int n, uint32_t ms)
{
    for (int i = 0; i < n; i++) {
        apply_levels(100, 1.0f, 1.0f, 0);
        vTaskDelay(pdMS_TO_TICKS(ms));
        apply(0, 0, 0);
        vTaskDelay(pdMS_TO_TICKS(ms));
    }
}

static void led_task(void *arg)
{
    cmd_t cmd;
    TickType_t wait = portMAX_DELAY;
    for (;;) {
        uint32_t fade_ms = 0;
        if (xQueueReceive(s_q, &cmd, wait) == pdTRUE) {
            switch (cmd.type) {
            case CMD_SET:
                fade_ms = cmd.transition_ms;
                break;
            case CMD_IDENTIFY:
                blink_pattern(3, 250);
                fade_ms = 300;
                break;
            case CMD_SHOW_LEVEL:
                apply(0, 0, 0);
                vTaskDelay(pdMS_TO_TICKS(400));
                blink_pattern(cmd.n, 350);
                fade_ms = 300;
                break;
            case CMD_REFRESH:
                fade_ms = cmd.transition_ms;
                break;
            }
        }
        wait = render(fade_ms);
    }
}

/* ---------- Öffentliche API ---------- */

esp_err_t lk_led_init(void)
{
    s_chain = lk_config_get().chain;

    gpio_config_t io = {
        .pin_bit_mask = 1ULL << PIN_NSLEEP,
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_config(&io));
    gpio_set_level(PIN_NSLEEP, 0);

    ledc_timer_config_t t = {
        .speed_mode = MODE,
        .duty_resolution = RES,
        .timer_num = TIMER,
        .freq_hz = CONFIG_LK_PWM_FREQ_HZ,
        .clk_cfg = LEDC_USE_RC_FAST_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&t));

    ledc_channel_config_t ca = {
        .gpio_num = PIN_IN1,
        .speed_mode = MODE,
        .channel = CH_A,
        .timer_sel = TIMER,
        .duty = 0,
        .hpoint = 0,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&ca));
    ledc_channel_config_t cb = ca;
    cb.gpio_num = PIN_IN2;
    cb.channel = CH_B;
    cb.hpoint = HPOINT_B;
    ESP_ERROR_CHECK(ledc_channel_config(&cb));

    /* Pins im Light-Sleep nicht umschalten */
    gpio_sleep_sel_dis(PIN_IN1);
    gpio_sleep_sel_dis(PIN_IN2);
    gpio_sleep_sel_dis(PIN_NSLEEP);

    ESP_ERROR_CHECK(ledc_fade_func_install(0));

    s_mtx = xSemaphoreCreateMutex();
    s_q = xQueueCreate(8, sizeof(cmd_t));
    if (!s_mtx || !s_q) {
        return ESP_ERR_NO_MEM;
    }
    if (xTaskCreate(led_task, "lk_led", 4096, NULL, 6, NULL) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    ESP_LOGI(TAG, "bereit, Kette=%s", lk_chain_to_str(s_chain));
    return ESP_OK;
}

void lk_led_set(const lk_led_state_t *st, uint32_t transition_ms)
{
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    s_state = *st;
    xSemaphoreGive(s_mtx);
    cmd_t c = {.type = CMD_SET, .transition_ms = transition_ms};
    xQueueSend(s_q, &c, pdMS_TO_TICKS(100));
}

void lk_led_get(lk_led_state_t *out)
{
    snapshot(out);
}

void lk_led_identify(void)
{
    cmd_t c = {.type = CMD_IDENTIFY};
    xQueueSend(s_q, &c, pdMS_TO_TICKS(100));
}

void lk_led_show_level(int n)
{
    cmd_t c = {.type = CMD_SHOW_LEVEL, .n = n};
    xQueueSend(s_q, &c, pdMS_TO_TICKS(100));
}

void lk_led_set_limit(float limit)
{
    if (fabsf(limit - s_limit) < 0.01f) {
        return;
    }
    s_limit = limit;
    cmd_t c = {.type = CMD_REFRESH, .transition_ms = 1000};
    xQueueSend(s_q, &c, 0);
}

float lk_led_load_fraction(void)
{
    return s_load;
}

float lk_led_expected_load(const lk_led_state_t *st)
{
    if (!st->on || st->brightness == 0) {
        return 0.0f;
    }
    const int n = (st->effect.type == LK_FX_STATIC) ? 1 : 64;
    float base = st->brightness / 100.0f, sum = 0.0f;
    for (int i = 0; i < n; i++) {
        float a, b;
        fx_value(st->effect.type, (i + 0.5f) / (float)n, &a, &b);
        float pa = fminf(base * a, s_limit), pb = fminf(base * b, s_limit);
        if (s_chain == LK_CHAIN_SINGLE) {
            sum += (float)to_duty(pa, DUTY_SINGLE) / (float)PERIOD;
        } else {
            sum += (float)(to_duty(pa, DUTY_HALF) + to_duty(pb, DUTY_HALF)) / (float)PERIOD;
        }
    }
    return sum / (float)n;
}

void lk_led_reconfigure(void)
{
    s_chain = lk_config_get().chain;
    xSemaphoreTake(s_mtx, portMAX_DELAY);
    if (s_chain == LK_CHAIN_SINGLE && s_state.effect.type == LK_FX_ALTERNATE) {
        s_state.effect.type = LK_FX_STATIC;
    }
    xSemaphoreGive(s_mtx);
    cmd_t c = {.type = CMD_REFRESH, .transition_ms = 0};
    xQueueSend(s_q, &c, pdMS_TO_TICKS(100));
}

static const char *const FX_NAMES[LK_FX_COUNT] = {"static", "breathe", "blink", "alternate"};

const char *lk_fx_to_str(lk_fx_type_t t)
{
    return (t < LK_FX_COUNT) ? FX_NAMES[t] : "static";
}

bool lk_fx_from_str(const char *s, lk_fx_type_t *out)
{
    for (int i = 0; i < LK_FX_COUNT; i++) {
        if (strcmp(s, FX_NAMES[i]) == 0) {
            *out = (lk_fx_type_t)i;
            return true;
        }
    }
    return false;
}

uint32_t lk_fx_default_period(lk_fx_type_t t)
{
    return t == LK_FX_BLINK ? 1000 : 4000;
}

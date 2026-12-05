/*
 * Taster gegen GND, aktiv low. Low-Level-Interrupt weckt aus dem Light-Sleep;
 * die ISR deaktiviert den Interrupt, danach pollt der Task bis zum Loslassen.
 */
#include "lk_button.h"

#include <stdbool.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_sleep.h"
#include "esp_timer.h"

#define PIN CONFIG_LK_PIN_BUTTON
#define DOUBLE_WINDOW_MS 400

static lk_btn_cb_t s_cb;
static TaskHandle_t s_task;

static void IRAM_ATTR button_isr(void *arg)
{
    gpio_intr_disable(PIN);
    BaseType_t hp = pdFALSE;
    vTaskNotifyGiveFromISR(s_task, &hp);
    portYIELD_FROM_ISR(hp);
}

static inline bool pressed(void)
{
    return gpio_get_level(PIN) == 0;
}

static uint32_t wait_release_ms(void)
{
    int64_t t0 = esp_timer_get_time();
    while (pressed()) {
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    return (uint32_t)((esp_timer_get_time() - t0) / 1000);
}

static void button_task(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        vTaskDelay(pdMS_TO_TICKS(20)); /* Entprellen */
        if (!pressed()) {
            gpio_intr_enable(PIN);
            continue;
        }

        uint32_t ms = wait_release_ms() + 20;
        lk_btn_event_t ev;
        if (ms >= 10000) {
            ev = LK_BTN_HOLD10;
        } else if (ms >= 3000) {
            ev = LK_BTN_HOLD3;
        } else if (ms >= 1000) {
            ev = LK_BTN_LONG;
        } else {
            ev = LK_BTN_SHORT;
            int64_t until = esp_timer_get_time() + DOUBLE_WINDOW_MS * 1000;
            while (esp_timer_get_time() < until) {
                vTaskDelay(pdMS_TO_TICKS(10));
                if (pressed()) {
                    vTaskDelay(pdMS_TO_TICKS(20));
                    if (pressed()) {
                        wait_release_ms();
                        ev = LK_BTN_DOUBLE;
                        break;
                    }
                }
            }
        }

        vTaskDelay(pdMS_TO_TICKS(30));
        gpio_intr_enable(PIN);
        if (s_cb) {
            s_cb(ev);
        }
    }
}

esp_err_t lk_button_init(lk_btn_cb_t cb)
{
    s_cb = cb;
    if (xTaskCreate(button_task, "lk_btn", 3072, NULL, 5, &s_task) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }

    gpio_config_t io = {
        .pin_bit_mask = 1ULL << PIN,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .intr_type = GPIO_INTR_LOW_LEVEL,
    };
    ESP_ERROR_CHECK(gpio_config(&io));

    esp_err_t err = gpio_install_isr_service(0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        return err;
    }
    ESP_ERROR_CHECK(gpio_isr_handler_add(PIN, button_isr, NULL));
    ESP_ERROR_CHECK(gpio_wakeup_enable(PIN, GPIO_INTR_LOW_LEVEL));
    ESP_ERROR_CHECK(esp_sleep_enable_gpio_wakeup());
    return ESP_OK;
}

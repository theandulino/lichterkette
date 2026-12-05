#pragma once

#include "esp_err.h"

typedef enum {
    LK_BTN_SHORT,  /* < 1 s */
    LK_BTN_DOUBLE, /* zwei kurze Klicks */
    LK_BTN_TRIPLE, /* drei kurze Klicks */
    LK_BTN_LONG,   /* 1-3 s */
    LK_BTN_HOLD3,  /* 3-10 s */
    LK_BTN_HOLD10, /* >= 10 s */
} lk_btn_event_t;

typedef void (*lk_btn_cb_t)(lk_btn_event_t ev);

esp_err_t lk_button_init(lk_btn_cb_t cb);

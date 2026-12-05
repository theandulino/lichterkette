#pragma once

#include "esp_err.h"

/** HTTP-API auf Port 80 starten (siehe docs/api.md). */
esp_err_t lk_api_start(void);

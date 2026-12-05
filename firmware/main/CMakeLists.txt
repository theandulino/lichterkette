idf_component_register(
    SRCS
        "main.c"
        "lk_config.c"
        "lk_led.c"
        "lk_battery.c"
        "lk_button.c"
        "lk_net.c"
        "lk_auth.c"
        "lk_api.c"
        "lk_timers.c"
    INCLUDE_DIRS "."
    REQUIRES
        nvs_flash esp_wifi esp_netif esp_event esp_http_server esp_adc
        esp_driver_ledc esp_driver_gpio esp_pm esp_timer app_update esp_app_format json
        mbedtls wifi_provisioning
)

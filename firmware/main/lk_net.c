#include "lk_net.h"

#include <stdio.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "mdns.h"
#include "wifi_provisioning/manager.h"
#include "wifi_provisioning/scheme_ble.h"
#include "lk_auth.h"
#include "lk_config.h"

static const char *TAG = "lk_net";

#define SERVICE_TYPE    "_lichter"
#define SERVICE_PROTO   "_tcp"
#define LISTEN_INTERVAL 3

static bool s_connected;
static bool s_time_synced;
static bool s_provisioning;
static bool s_services_started;
static int s_retry;
static char s_host[32];
static esp_timer_handle_t s_reconnect_timer;
static esp_timer_handle_t s_restart_timer;

static void reconnect_cb(void *arg)
{
    esp_wifi_connect();
}

static void restart_cb(void *arg)
{
    esp_restart();
}

static void on_sntp_sync(struct timeval *tv)
{
    lk_net_mark_time_synced("ntp");
}

static void start_services(void)
{
    if (s_services_started) {
        return;
    }
    s_services_started = true;
    esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
    cfg.sync_cb = on_sntp_sync;
    esp_netif_sntp_init(&cfg);
}

static void set_listen_interval(void)
{
    wifi_config_t c;
    if (esp_wifi_get_config(WIFI_IF_STA, &c) == ESP_OK && c.sta.ssid[0] != 0) {
        c.sta.listen_interval = LISTEN_INTERVAL;
        esp_wifi_set_config(WIFI_IF_STA, &c);
    }
}

static void event_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT) {
        switch (id) {
        case WIFI_EVENT_STA_START:
            if (!s_provisioning) {
                set_listen_interval();
            }
            esp_wifi_connect();
            break;
        case WIFI_EVENT_STA_DISCONNECTED: {
            s_connected = false;
            if (s_provisioning) {
                esp_wifi_connect();
                break;
            }
            int shift = s_retry < 6 ? s_retry : 6;
            uint64_t delay_ms = 1000ULL << shift; /* 1 s ... 64 s */
            s_retry++;
            ESP_LOGW(TAG, "getrennt, neuer Versuch in %llu ms", (unsigned long long)delay_ms);
            esp_timer_stop(s_reconnect_timer);
            esp_timer_start_once(s_reconnect_timer, delay_ms * 1000);
            break;
        }
        default:
            break;
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *ev = (ip_event_got_ip_t *)data;
        ESP_LOGI(TAG, "verbunden, IP " IPSTR, IP2STR(&ev->ip_info.ip));
        s_connected = true;
        s_retry = 0;
        if (!s_provisioning) {
            esp_wifi_set_ps(WIFI_PS_MAX_MODEM);
            /* Neue Firmware läuft und hat WLAN: Rollback abbrechen */
            esp_ota_mark_app_valid_cancel_rollback();
        }
        start_services();
    } else if (base == WIFI_PROV_EVENT) {
        switch (id) {
        case WIFI_PROV_CRED_RECV:
            ESP_LOGI(TAG, "WLAN-Daten empfangen");
            break;
        case WIFI_PROV_CRED_FAIL:
            ESP_LOGW(TAG, "Verbindung mit neuen WLAN-Daten fehlgeschlagen");
            wifi_prov_mgr_reset_sm_state_on_failure();
            break;
        case WIFI_PROV_CRED_SUCCESS:
            ESP_LOGI(TAG, "Einrichtung erfolgreich");
            lk_nvs_set_u8("justprov", 1);
            break;
        case WIFI_PROV_END:
            wifi_prov_mgr_deinit();
            /* Neustart: sauberer Zustand ohne BLE, mit Stromspar-Einstellungen */
            esp_timer_start_once(s_restart_timer, 1000 * 1000);
            break;
        default:
            break;
        }
    }
}

static void start_mdns(void)
{
    lk_config_t c = lk_config_get();
    if (mdns_init() != ESP_OK) {
        ESP_LOGE(TAG, "mDNS-Init fehlgeschlagen");
        return;
    }
    mdns_hostname_set(s_host);
    mdns_instance_name_set(c.name);
    mdns_txt_item_t txt[] = {
        {"id", lk_device_id()},
        {"name", c.name},
        {"group", c.group},
        {"fw", esp_app_get_description()->version},
        {"api", "1"},
        {"chain", lk_chain_to_str(c.chain)},
    };
    mdns_service_add(c.name, SERVICE_TYPE, SERVICE_PROTO, 80, txt, sizeof(txt) / sizeof(txt[0]));
}

void lk_net_update_mdns(void)
{
    lk_config_t c = lk_config_get();
    mdns_instance_name_set(c.name);
    mdns_service_instance_name_set(SERVICE_TYPE, SERVICE_PROTO, c.name);
    mdns_service_txt_item_set(SERVICE_TYPE, SERVICE_PROTO, "name", c.name);
    mdns_service_txt_item_set(SERVICE_TYPE, SERVICE_PROTO, "group", c.group);
    mdns_service_txt_item_set(SERVICE_TYPE, SERVICE_PROTO, "chain", lk_chain_to_str(c.chain));
}

esp_err_t lk_net_start(void)
{
    const char *id = lk_device_id();
    snprintf(s_host, sizeof(s_host), "lichter-%s", id + 6);

    ESP_ERROR_CHECK(esp_netif_init());
    esp_netif_t *sta = esp_netif_create_default_wifi_sta();
    esp_netif_set_hostname(sta, s_host);

    wifi_init_config_t wcfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wcfg));

    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_PROV_EVENT, ESP_EVENT_ANY_ID, event_handler, NULL));

    esp_timer_create_args_t rt = {.callback = reconnect_cb, .name = "wifi_rc"};
    ESP_ERROR_CHECK(esp_timer_create(&rt, &s_reconnect_timer));
    esp_timer_create_args_t st = {.callback = restart_cb, .name = "restart"};
    ESP_ERROR_CHECK(esp_timer_create(&st, &s_restart_timer));

    start_mdns();

    /* Nach erfolgreicher BLE-Einrichtung: Kopplungsfenster öffnen */
    uint8_t just = 0;
    if (lk_nvs_get_u8("justprov", &just) == ESP_OK && just) {
        lk_nvs_erase("justprov");
        lk_auth_open_pairing(600);
    }

    if (strlen(CONFIG_LK_DEV_WIFI_SSID) > 0) {
        ESP_LOGW(TAG, "Entwicklungsmodus: feste WLAN-Daten");
        wifi_config_t c = {0};
        strlcpy((char *)c.sta.ssid, CONFIG_LK_DEV_WIFI_SSID, sizeof(c.sta.ssid));
        strlcpy((char *)c.sta.password, CONFIG_LK_DEV_WIFI_PASS, sizeof(c.sta.password));
        c.sta.listen_interval = LISTEN_INTERVAL;
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &c));
        return esp_wifi_start();
    }

    wifi_prov_mgr_config_t pcfg = {
        .scheme = wifi_prov_scheme_ble,
        .scheme_event_handler = WIFI_PROV_SCHEME_BLE_EVENT_HANDLER_FREE_BTDM,
    };
    ESP_ERROR_CHECK(wifi_prov_mgr_init(pcfg));

    bool provisioned = false;
    ESP_ERROR_CHECK(wifi_prov_mgr_is_provisioned(&provisioned));
    if (!provisioned) {
        s_provisioning = true;
        char service[16];
        snprintf(service, sizeof(service), "LK_%s", id + 6);
        ESP_LOGI(TAG, "starte BLE-Einrichtung als %s", service);
        return wifi_prov_mgr_start_provisioning(WIFI_PROV_SECURITY_1,
                                                (const void *)CONFIG_LK_PROV_POP, service, NULL);
    }

    wifi_prov_mgr_deinit();
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    return esp_wifi_start();
}

bool lk_net_connected(void)
{
    return s_connected;
}

int lk_net_rssi(void)
{
    wifi_ap_record_t ap;
    if (s_connected && esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        return ap.rssi;
    }
    return 0;
}

bool lk_net_time_synced(void)
{
    return s_time_synced;
}

void lk_net_mark_time_synced(const char *source)
{
    if (!s_time_synced) {
        ESP_LOGI(TAG, "Uhrzeit gesetzt (Quelle: %s)", source);
    }
    s_time_synced = true;
}

void lk_net_factory_reset(void)
{
    ESP_LOGW(TAG, "Werksreset");
    lk_auth_clear();
    esp_wifi_restore();
    esp_restart();
}

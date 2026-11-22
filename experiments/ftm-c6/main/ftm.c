#include <ctype.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include "esp_chip_info.h"
#include "esp_event.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"

typedef struct {
    wifi_ftm_status_t status;
    uint8_t count;
    uint32_t cm, rtt;
    int64_t received_us;
} report_t;
static QueueHandle_t mailbox;
static uint8_t peer[6];
static bool parse_peer(const char *text) {
    if (strlen(text) != 17)
        return false;
    for (int i = 0; i < 6; i++) {
        unsigned value;
        if (!isxdigit((unsigned char)text[i * 3]) || !isxdigit((unsigned char)text[i * 3 + 1]) ||
            (i < 5 && text[i * 3 + 2] != ':') || sscanf(text + i * 3, "%2x", &value) != 1)
            return false;
        peer[i] = value;
    }
    const uint8_t zero[6] = {0};
    return !(peer[0] & 1) && memcmp(peer, zero, 6) != 0;
}
static void on_report(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg;
    (void)base;
    (void)id;
    const wifi_event_ftm_report_t *f = data;
    if (memcmp(peer, f->peer_mac, 6) != 0)
        return;
    report_t r = {.status = f->status,
                  .count = f->ftm_report_num_entries,
                  .cm = f->dist_est,
                  .rtt = f->rtt_est,
                  .received_us = esp_timer_get_time()};
    xQueueOverwrite(mailbox, &r);
}
void app_main(void) {
    esp_chip_info_t chip;
    esp_chip_info(&chip);
    if (chip.model != CHIP_ESP32C6 || chip.revision < 2) {
        puts("{\"status\":\"unsupported_revision\"}");
        return;
    }
    if (!parse_peer(CONFIG_LAB_RESPONDER_BSSID)) {
        puts("{\"status\":\"responder_unconfigured_wifi_off\"}");
        return;
    }
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    mailbox = xQueueCreate(1, sizeof(report_t));
    configASSERT(mailbox);
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_FTM_REPORT, on_report, NULL));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_channel(CONFIG_LAB_RESPONDER_CHANNEL, WIFI_SECOND_CHAN_NONE));
    uint32_t boot;
    do {
        boot = esp_random();
    } while (!boot);
    wifi_ftm_initiator_cfg_t cfg = {.channel = CONFIG_LAB_RESPONDER_CHANNEL,
                                    .frm_count = 16,
                                    .burst_period = 2,
                                    .use_get_report_api = true};
    memcpy(cfg.resp_mac, peer, 6);
    for (unsigned attempt = 1; attempt <= CONFIG_LAB_REPORT_LIMIT; attempt++) {
        int64_t start = esp_timer_get_time();
        esp_err_t result = esp_wifi_ftm_initiate_session(&cfg);
        report_t r = {0};
        bool got = result == ESP_OK && xQueueReceive(mailbox, &r, pdMS_TO_TICKS(5000)) == pdTRUE;
        bool valid = got && r.status == FTM_STATUS_SUCCESS && r.count > 0 && r.cm != UINT32_MAX &&
                     r.rtt != UINT32_MAX;
        printf("{\"schema\":1,\"boot\":%" PRIu32 ",\"attempt\":%u,\"bssid\":\"" MACSTR
               "\",\"channel\":%d,\"start_us\":%" PRId64 ",\"report_us\":%" PRId64
               ",\"status\":\"%s\",\"sdk_status\":%d,\"entries\":%u",
               boot, attempt, MAC2STR(peer), cfg.channel, start,
               got ? r.received_us : esp_timer_get_time(),
               valid              ? "ok"
               : got              ? "report_failed"
               : result == ESP_OK ? "timeout"
                                  : "start_failed",
               got ? (int)r.status : (int)result, r.count);
        if (valid)
            printf(",\"distance_cm\":%" PRIu32 ",\"rtt_ns\":%" PRIu32, r.cm, r.rtt);
        puts("}");
        fflush(stdout);
        if (got)
            esp_wifi_ftm_get_report(NULL, 0);
        if (!got && result == ESP_OK) {
            esp_wifi_ftm_end_session();
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    ESP_ERROR_CHECK(esp_wifi_stop());
    ESP_ERROR_CHECK(esp_event_handler_unregister(WIFI_EVENT, WIFI_EVENT_FTM_REPORT, on_report));
    ESP_ERROR_CHECK(esp_wifi_deinit());
}

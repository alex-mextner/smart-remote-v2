#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "host/ble_hs.h"
#include "esp_log.h"
#include <stdatomic.h>
#include <stdbool.h>
#include <string.h>

// Passive receivers can enroll the broadcaster by its public address.
static atomic_bool synced;
static uint8_t addr_type;
static void sync_host(void) {
    if (ble_hs_id_infer_auto(0, &addr_type) == 0)
        atomic_store(&synced, true);
}
static void reset_host(int reason) {
    ESP_LOGW("beacon", "Host reset %d", reason);
    atomic_store(&synced, false);
}
static void host(void *arg) {
    (void)arg;
    nimble_port_run();
    nimble_port_freertos_deinit();
}
void beacon_init(void) {
    if (nimble_port_init() != ESP_OK) {
        ESP_LOGW("beacon", "NimBLE unavailable");
        return;
    }
    ble_hs_cfg.sync_cb = sync_host;
    ble_hs_cfg.reset_cb = reset_host;
    nimble_port_freertos_init(host);
}
void beacon_enable(bool enabled) {
    if (!atomic_load(&synced))
        return;
    if (!enabled) {
        if (ble_gap_adv_active())
            ble_gap_adv_stop();
        return;
    }
    if (ble_gap_adv_active())
        return;
    static const uint8_t name[] = "SmartRemoteV2";
    struct ble_hs_adv_fields fields = {.flags = BLE_HS_ADV_F_BREDR_UNSUP,
                                       .name = name,
                                       .name_len = sizeof(name) - 1,
                                       .name_is_complete = 1};
    if (ble_gap_adv_set_fields(&fields))
        return;
    struct ble_gap_adv_params params = {.conn_mode = BLE_GAP_CONN_MODE_NON,
                                        .disc_mode = BLE_GAP_DISC_MODE_NON,
                                        .itvl_min = 800,
                                        .itvl_max = 880};
    ble_gap_adv_start(addr_type, NULL, BLE_HS_FOREVER, &params, NULL, NULL);
}

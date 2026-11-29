#include "radio.h"
#include "pose.h"
#include "esp_zigbee_core.h"
#include "zboss_api.h"
#include "ha/esp_zigbee_ha_standard.h"
#include "esp_timer.h"
#include "esp_pm.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include <stdatomic.h>
#include <string.h>
#define EP 1
#define CLUSTER 0xfc31
static _Atomic uint32_t generation;
static bool tc_rejoin_pending;
static uint32_t tc_rejoin_delay_ms = 3000;
typedef struct {
    uint8_t cmd, size, bytes[66];
    uint32_t received, generation;
} received_t;
static QueueHandle_t inbox;
static uint32_t millis(void) { return esp_timer_get_time() / 1000; }
static esp_err_t incoming(esp_zb_core_action_callback_id_t id, const void *data) {
    if (id != ESP_ZB_CORE_CMD_CUSTOM_CLUSTER_REQ_CB_ID)
        return ESP_OK;
    const esp_zb_zcl_custom_cluster_command_message_t *m = data;
    received_t v = {.received = millis(), .generation = radio_generation()};
    if (!m || m->info.status != ESP_ZB_ZCL_STATUS_SUCCESS || m->info.cluster != CLUSTER ||
        m->info.command.direction != ESP_ZB_ZCL_CMD_DIRECTION_TO_SRV || m->info.command.is_common ||
        (m->info.header.fc & 4) || m->info.profile != ESP_ZB_AF_HA_PROFILE_ID ||
        m->info.src_endpoint != EP || m->info.dst_endpoint != EP ||
        m->info.src_address.u.short_addr != 0 ||
        (m->info.command.id != 1 && m->info.command.id != 2 && m->info.command.id != 4) ||
        !m->data.value || m->data.size < 2 || m->data.size > 67)
        return ESP_ERR_INVALID_ARG;
    const uint8_t *p = m->data.value;
    if (*p != m->data.size - 1)
        return ESP_ERR_INVALID_ARG;
    v.cmd = m->info.command.id;
    v.size = *p;
    memcpy(v.bytes, p + 1, v.size);
    return xQueueSend(inbox, &v, 0) == pdTRUE ? ESP_OK : ESP_ERR_NO_MEM;
}
bool radio_receive(uint32_t expected, uint8_t *cmd, uint8_t *bytes, uint8_t *size, uint32_t *age) {
    received_t v;
    do {
        if (!link_current(expected, radio_generation()) || xQueueReceive(inbox, &v, 0) != pdTRUE)
            return false;
    } while (v.generation != expected);
    *cmd = v.cmd;
    *size = v.size;
    *age = millis() - v.received;
    memcpy(bytes, v.bytes, v.size);
    return true;
}
uint32_t radio_generation(void) { return atomic_load(&generation); }
static void record_link(bool joined) {
    atomic_store(&generation, link_signal(radio_generation(), joined));
}
static bool transmit(uint32_t expected, uint8_t cmd, const uint8_t *bytes, size_t size) {
    if (size > POSE_BYTES || !esp_zb_lock_acquire(0))
        return false;
    if (!link_current(expected, radio_generation())) {
        esp_zb_lock_release();
        return false;
    }
    uint8_t payload[POSE_BYTES + 1] = {size};
    memcpy(payload + 1, bytes, size);
    esp_zb_zcl_custom_cluster_cmd_req_t r = {0};
    r.zcl_basic_cmd.dst_addr_u.addr_short = 0;
    r.zcl_basic_cmd.dst_endpoint = EP;
    r.zcl_basic_cmd.src_endpoint = EP;
    r.address_mode = ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT;
    r.cluster_id = CLUSTER;
    r.profile_id = ESP_ZB_AF_HA_PROFILE_ID;
    r.direction = ESP_ZB_ZCL_CMD_DIRECTION_TO_CLI;
    r.custom_cmd_id = cmd;
    r.data.type = ESP_ZB_ZCL_ATTR_TYPE_OCTET_STRING;
    r.data.size = size + 1;
    r.data.value = payload;
    esp_zb_zcl_custom_cluster_cmd_req(&r);
    esp_zb_lock_release();
    return true;
}
bool radio_send(uint32_t expected, packet_t *f) {
    uint8_t bytes[28];
    encode(bytes, f);
    return transmit(expected, 0, bytes, 28);
}
bool radio_pose(uint32_t expected, uint32_t session, uint32_t seq, const float q[4], uint8_t quality,
                 uint32_t orientation_epoch, uint32_t sample_uptime_ms) {
    uint8_t bytes[POSE_BYTES];
    encode_pose(bytes, session, seq, sample_uptime_ms, q, quality, orientation_epoch);
    return transmit(expected, 3, bytes, POSE_BYTES);
}
static void steer(uint8_t mode) { esp_zb_bdb_start_top_level_commissioning(mode); }
static void retry_tc_rejoin(uint8_t param) {
    (void)param;
    if (!tc_rejoin_pending)
        return;
    tc_rejoin_pending = false;
    if (!(radio_generation() & 1u)) {
        // Advance only for an actual retry, not duplicate failure notifications.
        tc_rejoin_delay_ms *= 2;
        if (tc_rejoin_delay_ms > 60000)
            tc_rejoin_delay_ms = 60000;
        // This callback runs on the Zigbee scheduler. Zero requests automatic
        // buffer allocation from the pinned public ZBOSS 1.6.4 API.
        zb_bdb_initiate_tc_rejoin(0);
    }
}
static void cancel_tc_rejoin(void) {
    tc_rejoin_pending = false;
    tc_rejoin_delay_ms = 3000;
    esp_zb_scheduler_alarm_cancel(retry_tc_rejoin, 0);
}
void esp_zb_app_signal_handler(esp_zb_app_signal_t *s) {
    switch (*s->p_app_signal) {
    case ESP_ZB_ZDO_SIGNAL_SKIP_STARTUP:
        steer(ESP_ZB_BDB_MODE_INITIALIZATION);
        break;
    case ESP_ZB_BDB_SIGNAL_DEVICE_FIRST_START:
    case ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT:
        if (s->esp_err_status == ESP_OK && !esp_zb_bdb_is_factory_new()) {
            cancel_tc_rejoin();
            record_link(true);
        } else
            esp_zb_scheduler_alarm(steer, ESP_ZB_BDB_MODE_NETWORK_STEERING, 1000);
        break;
    case ESP_ZB_BDB_SIGNAL_STEERING:
        // Steering has its own retry path; do not run two recovery procedures.
        cancel_tc_rejoin();
        record_link(s->esp_err_status == ESP_OK);
        if (s->esp_err_status != ESP_OK)
            esp_zb_scheduler_alarm(steer, ESP_ZB_BDB_MODE_NETWORK_STEERING, 3000);
        break;
    case ESP_ZB_COMMON_SIGNAL_CAN_SLEEP:
        esp_zb_sleep_now();
        break;
    case ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE:
        record_link(s->esp_err_status == ESP_OK);
        if (s->esp_err_status == ESP_OK)
            cancel_tc_rejoin();
        else if (!tc_rejoin_pending) {
            tc_rejoin_pending = true;
            esp_zb_scheduler_alarm(retry_tc_rejoin, 0, tc_rejoin_delay_ms);
        }
        break;
    case ESP_ZB_ZDO_SIGNAL_LEAVE:
        if (s->esp_err_status == ESP_OK) {
            cancel_tc_rejoin();
            record_link(false);
        }
        break;
    case ESP_ZB_NWK_SIGNAL_NO_ACTIVE_LINKS_LEFT:
        if (s->esp_err_status == ESP_OK)
            record_link(false);
        break;
    default:
        break;
    }
}
static void zigbee_task(void *arg) {
    (void)arg;
    esp_zb_cfg_t cfg = {
        .esp_zb_role = ESP_ZB_DEVICE_TYPE_ED,
        .install_code_policy = false,
        .nwk_cfg.zed_cfg = {.ed_timeout = ESP_ZB_ED_AGING_TIMEOUT_64MIN, .keep_alive = 1000}};
    esp_zb_sleep_enable(true);
    esp_zb_init(&cfg);
    esp_zb_cluster_list_t *clusters = esp_zb_zcl_cluster_list_create();
    esp_zb_basic_cluster_cfg_t basic = {.zcl_version = 3, .power_source = 3};
    esp_zb_attribute_list_t *attrs = esp_zb_basic_cluster_create(&basic);
    static char maker[] = "\x09"
                          "Ultra DIY",
                model[] = "\x0d"
                          "SmartRemoteV2";
    ESP_ERROR_CHECK(
        esp_zb_basic_cluster_add_attr(attrs, ESP_ZB_ZCL_ATTR_BASIC_MANUFACTURER_NAME_ID, maker));
    ESP_ERROR_CHECK(
        esp_zb_basic_cluster_add_attr(attrs, ESP_ZB_ZCL_ATTR_BASIC_MODEL_IDENTIFIER_ID, model));
    ESP_ERROR_CHECK(
        esp_zb_cluster_list_add_basic_cluster(clusters, attrs, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE));
    ESP_ERROR_CHECK(esp_zb_cluster_list_add_custom_cluster(
        clusters, esp_zb_zcl_attr_list_create(CLUSTER), ESP_ZB_ZCL_CLUSTER_SERVER_ROLE));
    esp_zb_ep_list_t *eps = esp_zb_ep_list_create();
    esp_zb_endpoint_config_t ep = {.endpoint = EP,
                                   .app_profile_id = ESP_ZB_AF_HA_PROFILE_ID,
                                   .app_device_id = 0x0006,
                                   .app_device_version = 0};
    ESP_ERROR_CHECK(esp_zb_ep_list_add_ep(eps, clusters, ep));
    ESP_ERROR_CHECK(esp_zb_device_register(eps));
    esp_zb_core_action_handler_register(incoming);
    esp_zb_set_primary_network_channel_set(ESP_ZB_TRANSCEIVER_ALL_CHANNELS_MASK);
    ESP_ERROR_CHECK(esp_zb_start(false));
    esp_zb_stack_main_loop();
    vTaskDelete(NULL);
}
void radio_init(void) {
    esp_pm_config_t pm = {.min_freq_mhz = 80, .max_freq_mhz = 160, .light_sleep_enable = true};
    ESP_ERROR_CHECK(esp_pm_configure(&pm));
    esp_zb_platform_config_t platform = {
        .radio_config = {.radio_mode = ZB_RADIO_MODE_NATIVE},
        .host_config = {.host_connection_mode = ZB_HOST_CONNECTION_MODE_NONE}};
    ESP_ERROR_CHECK(esp_zb_platform_config(&platform));
    inbox = xQueueCreate(24, sizeof(received_t));
    configASSERT(inbox);
    BaseType_t ok = xTaskCreate(zigbee_task, "zigbee", 6144, NULL, 5, NULL);
    configASSERT(ok == pdPASS);
}

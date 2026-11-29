#pragma once
/* SDK types needed to compile the real radio.c in the host signal tests.
 * The IDF gate separately checks these calls against the pinned real headers. */
#include "app_platform.h"
typedef int esp_err_t;
typedef int esp_zb_core_action_callback_id_t;
typedef void (*esp_zb_callback_t)(uint8_t);
typedef void *QueueHandle_t;
typedef int BaseType_t;
enum { ESP_FAIL=-1, ESP_ERR_INVALID_ARG=1, ESP_ERR_NO_MEM=2,
       ESP_ZB_CORE_CMD_CUSTOM_CLUSTER_REQ_CB_ID=1, ESP_ZB_ZCL_STATUS_SUCCESS=0,
       ESP_ZB_ZCL_CMD_DIRECTION_TO_SRV=0, ESP_ZB_ZCL_CMD_DIRECTION_TO_CLI=1,
       ESP_ZB_AF_HA_PROFILE_ID=260, ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT=2,
       ESP_ZB_ZCL_ATTR_TYPE_OCTET_STRING=65,
       ESP_ZB_ZDO_SIGNAL_SKIP_STARTUP=1, ESP_ZB_BDB_SIGNAL_DEVICE_FIRST_START,
       ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT, ESP_ZB_BDB_SIGNAL_STEERING,
       ESP_ZB_COMMON_SIGNAL_CAN_SLEEP, ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,
       ESP_ZB_NWK_SIGNAL_NO_ACTIVE_LINKS_LEFT, ESP_ZB_ZDO_SIGNAL_LEAVE,
       ESP_ZB_BDB_MODE_INITIALIZATION=0, ESP_ZB_BDB_MODE_NETWORK_STEERING=2,
       ESP_ZB_DEVICE_TYPE_ED=2, ESP_ZB_ED_AGING_TIMEOUT_64MIN=6,
       ESP_ZB_ZCL_ATTR_BASIC_MANUFACTURER_NAME_ID=4, ESP_ZB_ZCL_ATTR_BASIC_MODEL_IDENTIFIER_ID=5,
       ESP_ZB_ZCL_CLUSTER_SERVER_ROLE=1, ESP_ZB_TRANSCEIVER_ALL_CHANNELS_MASK=0x07fff800,
       ZB_RADIO_MODE_NATIVE=0, ZB_HOST_CONNECTION_MODE_NONE=0, pdTRUE=1, pdPASS=1 };
#define configASSERT(test) assert(test)
typedef struct { uint32_t *p_app_signal; esp_err_t esp_err_status; } esp_zb_app_signal_t;
typedef struct {
    struct {
        int status, cluster, profile, src_endpoint, dst_endpoint;
        struct { int direction, is_common, id; } command;
        struct { unsigned fc; } header;
        struct { union { uint16_t short_addr; } u; } src_address;
    } info;
    struct { void *value; size_t size; } data;
} esp_zb_zcl_custom_cluster_command_message_t;
typedef struct {
    struct { union { uint16_t addr_short; } dst_addr_u; uint8_t dst_endpoint, src_endpoint; } zcl_basic_cmd;
    int address_mode, cluster_id, profile_id, direction, custom_cmd_id;
    struct { int type; size_t size; void *value; } data;
} esp_zb_zcl_custom_cluster_cmd_req_t;
typedef struct { int esp_zb_role; bool install_code_policy; union {
    struct { int ed_timeout; uint32_t keep_alive; } zed_cfg; } nwk_cfg; } esp_zb_cfg_t;
typedef struct { int unused; } esp_zb_cluster_list_t;
typedef struct { int unused; } esp_zb_attribute_list_t;
typedef struct { int unused; } esp_zb_ep_list_t;
typedef struct { int zcl_version, power_source; } esp_zb_basic_cluster_cfg_t;
typedef struct { int endpoint, app_profile_id, app_device_id, app_device_version; } esp_zb_endpoint_config_t;
typedef struct { int min_freq_mhz, max_freq_mhz; bool light_sleep_enable; } esp_pm_config_t;
typedef struct { struct { int radio_mode; } radio_config;
                 struct { int host_connection_mode; } host_config; } esp_zb_platform_config_t;
int xQueueSend(QueueHandle_t, const void *, uint32_t);
int xQueueReceive(QueueHandle_t, void *, uint32_t);
QueueHandle_t xQueueCreate(unsigned, unsigned);
BaseType_t xTaskCreate(void (*)(void *), const char *, unsigned, void *, unsigned, void *);
void vTaskDelete(void *);
bool esp_zb_lock_acquire(uint32_t);
void esp_zb_lock_release(void);
void esp_zb_zcl_custom_cluster_cmd_req(esp_zb_zcl_custom_cluster_cmd_req_t *);
esp_err_t esp_zb_bdb_start_top_level_commissioning(uint8_t);
bool esp_zb_bdb_is_factory_new(void);
void esp_zb_sleep_now(void);
void esp_zb_scheduler_alarm(esp_zb_callback_t, uint8_t, uint32_t);
void esp_zb_scheduler_alarm_cancel(esp_zb_callback_t, uint8_t);
void zb_bdb_initiate_tc_rejoin(uint8_t);
void esp_zb_sleep_enable(bool);
void esp_zb_init(esp_zb_cfg_t *);
esp_zb_cluster_list_t *esp_zb_zcl_cluster_list_create(void);
esp_zb_attribute_list_t *esp_zb_basic_cluster_create(esp_zb_basic_cluster_cfg_t *);
esp_err_t esp_zb_basic_cluster_add_attr(esp_zb_attribute_list_t *, int, void *);
esp_err_t esp_zb_cluster_list_add_basic_cluster(esp_zb_cluster_list_t *, esp_zb_attribute_list_t *, int);
esp_err_t esp_zb_cluster_list_add_custom_cluster(esp_zb_cluster_list_t *, esp_zb_attribute_list_t *, int);
esp_zb_attribute_list_t *esp_zb_zcl_attr_list_create(int);
esp_zb_ep_list_t *esp_zb_ep_list_create(void);
esp_err_t esp_zb_ep_list_add_ep(esp_zb_ep_list_t *, esp_zb_cluster_list_t *, esp_zb_endpoint_config_t);
esp_err_t esp_zb_device_register(esp_zb_ep_list_t *);
void esp_zb_core_action_handler_register(esp_err_t (*)(esp_zb_core_action_callback_id_t, const void *));
esp_err_t esp_zb_set_primary_network_channel_set(uint32_t);
esp_err_t esp_zb_start(bool);
void esp_zb_stack_main_loop(void);
esp_err_t esp_pm_configure(esp_pm_config_t *);
esp_err_t esp_zb_platform_config(esp_zb_platform_config_t *);

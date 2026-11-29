/* Exercise the actual SDK signal dispatch, not a second model of that handler. */
#include "../main/radio.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
static esp_zb_callback_t scheduled;
static uint8_t scheduled_param;
static uint32_t delay_ms;
static unsigned retry_calls;
static unsigned steering_calls;
static unsigned schedule_calls;

void esp_zb_scheduler_alarm(esp_zb_callback_t cb, uint8_t param, uint32_t delay) {
    assert(!scheduled); // A duplicate failure must coalesce, not queue two retries.
    schedule_calls++;
    scheduled=cb; scheduled_param=param; delay_ms=delay;
}
void esp_zb_scheduler_alarm_cancel(esp_zb_callback_t cb, uint8_t param) {
    if (scheduled==cb && scheduled_param==param) scheduled=NULL;
}
void zb_bdb_initiate_tc_rejoin(uint8_t param) { assert(param==0); retry_calls++; }
esp_err_t esp_zb_bdb_start_top_level_commissioning(uint8_t mode) {
    assert(mode==ESP_ZB_BDB_MODE_NETWORK_STEERING); steering_calls++; return ESP_OK;
}
bool esp_zb_bdb_is_factory_new(void) { return false; }
void esp_zb_sleep_now(void) {}
static void signal_status(uint32_t signal, esp_err_t result) {
    esp_zb_app_signal_t s={.p_app_signal=&signal,.esp_err_status=result};
    esp_zb_app_signal_handler(&s);
}
static esp_zb_callback_t failed_rejoin(void) {
    signal_status(ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT,ESP_OK);
    assert(radio_generation()&1u);
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(!(radio_generation()&1u));
    assert(scheduled && delay_ms==3000 && !retry_calls);
    return scheduled;
}
static void callback_from_scheduler(void) {
    esp_zb_callback_t cb=scheduled; uint8_t p=scheduled_param;
    assert(cb); scheduled=NULL; cb(p);
}
static void retry_is_scheduled_once(void) {
    failed_rejoin();
    const uint32_t delays[]={3000,6000,12000,24000,48000,60000,60000};
    for (unsigned i=0;i<sizeof(delays)/sizeof(delays[0]);i++) {
        assert(scheduled && delay_ms==delays[i] && retry_calls==i);
        unsigned before=schedule_calls;
        esp_zb_callback_t pending=scheduled;
        signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
        assert(schedule_calls==before && scheduled==pending && delay_ms==delays[i]);
        callback_from_scheduler(); assert(retry_calls==i+1 && !scheduled);
        if (i+1<sizeof(delays)/sizeof(delays[0]))
            signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    }
}
static void success_cancels(uint32_t signal) {
    failed_rejoin(); callback_from_scheduler();
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(delay_ms==6000);
    esp_zb_callback_t stale=scheduled;
    signal_status(signal,ESP_OK);
    assert((radio_generation()&1u) && !scheduled);
    stale(0); assert(retry_calls==1); // Even a late invocation cannot restart joining.
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(scheduled && delay_ms==3000); // Recovery starts at its initial interval again.
}
static void leave_cancels(void) {
    failed_rejoin(); callback_from_scheduler();
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(delay_ms==6000);
    esp_zb_callback_t stale=scheduled;
    signal_status(ESP_ZB_ZDO_SIGNAL_LEAVE,ESP_OK);
    assert(!(radio_generation()&1u) && !scheduled);
    stale(0); assert(retry_calls==1);
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(scheduled && delay_ms==3000);
}
static void steering_owns_its_failure_recovery(void) {
    failed_rejoin(); callback_from_scheduler();
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(delay_ms==6000);
    esp_zb_callback_t stale=scheduled;
    signal_status(ESP_ZB_BDB_SIGNAL_STEERING,ESP_FAIL);
    assert(scheduled && delay_ms==3000 && !(radio_generation()&1u));
    stale(0); assert(retry_calls==1);
    callback_from_scheduler();
    assert(steering_calls==1 && retry_calls==1 && !scheduled);
    signal_status(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE,ESP_FAIL);
    assert(scheduled && delay_ms==3000);
}
int main(int argc, char **argv) {
    assert(argc==2);
    if (!strcmp(argv[1],"tc-retry")) retry_is_scheduled_once();
    else if (!strcmp(argv[1],"tc-success")) success_cancels(ESP_ZB_BDB_SIGNAL_TC_REJOIN_DONE);
    else if (!strcmp(argv[1],"steering-success")) success_cancels(ESP_ZB_BDB_SIGNAL_STEERING);
    else if (!strcmp(argv[1],"reboot-success")) success_cancels(ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT);
    else if (!strcmp(argv[1],"explicit-leave")) leave_cancels();
    else if (!strcmp(argv[1],"steering-failure")) steering_owns_its_failure_recovery();
    else abort();
    puts(argv[1]);
}

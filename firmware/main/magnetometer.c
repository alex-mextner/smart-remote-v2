#include "magnetometer.h"
#include "sdkconfig.h"
#if CONFIG_REMOTE_BMM150
#include "vendor/bmm150/bmm150.h"
#include "esp_timer.h"
#include "esp_rom_sys.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <math.h>
#include <string.h>
static i2c_master_dev_handle_t handle;
static struct bmm150_dev sensor;
static bool available;
static BMM150_INTF_RET_TYPE read_regs(uint8_t reg, uint8_t *data, uint32_t len, void *context) {
    i2c_master_dev_handle_t device = *(i2c_master_dev_handle_t *)context;
    return i2c_master_transmit_receive(device, &reg, 1, data, len, 12) == ESP_OK ? 0 : -1;
}
static BMM150_INTF_RET_TYPE write_regs(uint8_t reg, const uint8_t *data, uint32_t len,
                                     void *context) {
    i2c_master_dev_handle_t device = *(i2c_master_dev_handle_t *)context;
    uint8_t bytes[32] = {reg};
    if (!len || len >= sizeof(bytes))
        return -1;
    memcpy(bytes + 1, data, len);
    return i2c_master_transmit(device, bytes, len + 1, 12) == ESP_OK ? 0 : -1;
}
static void delay_us(uint32_t delay, void *context) {
    (void)context;
    if (delay >= 1000)
        vTaskDelay(pdMS_TO_TICKS((delay + 999) / 1000));
    else
        esp_rom_delay_us(delay);
}
void magnetometer_init(i2c_master_bus_handle_t bus) {
    if (i2c_master_probe(bus, 0x13, 25) != ESP_OK) {
        ESP_LOGW("mag", "Optional BMM150 at 0x13 is absent");
        return;
    }
    i2c_device_config_t config = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                                 .device_address = 0x13, .scl_speed_hz = 100000};
    if (i2c_master_bus_add_device(bus, &config, &handle) != ESP_OK)
        return;
    sensor = (struct bmm150_dev){.intf = BMM150_I2C_INTF, .intf_ptr = &handle,
                                 .read = read_regs, .write = write_regs, .delay_us = delay_us};
    struct bmm150_settings settings = {.preset_mode = BMM150_PRESETMODE_REGULAR,
                                       .pwr_mode = BMM150_POWERMODE_NORMAL};
    available = bmm150_init(&sensor) == BMM150_OK &&
                bmm150_set_presetmode(&settings, &sensor) == BMM150_OK &&
                bmm150_set_op_mode(&settings, &sensor) == BMM150_OK;
    if (!available)
        ESP_LOGW("mag", "BMM150 identification/trim/preset failed");
    else
        ESP_LOGI("mag", "BMM150 factory compensation available; heading remains uncalibrated");
}
bool magnetometer_read(float field[3], int64_t *sample_us) {
    if (!available)
        return false;
    uint8_t status;
    if (bmm150_get_regs(BMM150_REG_DATA_READY_STATUS, &status, 1, &sensor) != BMM150_OK ||
        !(status & 1))
        return false;
    int64_t before = esp_timer_get_time();
    // Read raw XYZ/RHALL once, reject ADC overflow, then use Bosch trim compensation.
    uint8_t data[8];
    if (bmm150_get_regs(BMM150_REG_DATA_X_LSB, data, sizeof(data), &sensor) != BMM150_OK)
        return false;
    *sample_us = (before + esp_timer_get_time()) / 2;
    int16_t x = (int8_t)data[1] * 32 + (data[0] >> 3);
    int16_t y = (int8_t)data[3] * 32 + (data[2] >> 3);
    int16_t z = (int8_t)data[5] * 128 + (data[4] >> 1);
    uint16_t hall = ((uint16_t)data[7] << 6) | (data[6] >> 2);
    if (x == BMM150_OVERFLOW_ADCVAL_XYAXES_FLIP || y == BMM150_OVERFLOW_ADCVAL_XYAXES_FLIP ||
        z == BMM150_OVERFLOW_ADCVAL_ZAXIS_HALL || !hall || !sensor.trim_data.dig_z1 ||
        !sensor.trim_data.dig_z2 || !sensor.trim_data.dig_xyz1)
        return false;
    struct bmm150_mag_data compensated;
    if (bmm150_aux_mag_data(data, &compensated, &sensor) != BMM150_OK)
        return false;
    if (!isfinite(compensated.x) || !isfinite(compensated.y) || !isfinite(compensated.z))
        return false;
    field[0] = compensated.x;
    field[1] = compensated.y;
    field[2] = compensated.z;
    return true;
}
#else
void magnetometer_init(i2c_master_bus_handle_t bus) { (void)bus; }
bool magnetometer_read(float field[3], int64_t *sample_us) {
    (void)field;
    (void)sample_us;
    return false;
}
#endif

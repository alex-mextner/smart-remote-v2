#include "board.h"
#include "bsp/esp-bsp.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "wire.h"
#include "magnetometer.h"
#include "attitude.h"
#include "nvs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include <math.h>
#include <string.h>

static i2c_master_dev_handle_t imu, keys, haptic;
static int output_cache = -1;
static float gyro_bias[3];
static i2c_master_dev_handle_t device(uint8_t address) {
    i2c_master_bus_handle_t bus = bsp_i2c_get_handle();
    i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = address, .scl_speed_hz = 100000};
    i2c_master_dev_handle_t dev = NULL;
    if (i2c_master_probe(bus, address, 25) == ESP_OK)
        ESP_ERROR_CHECK(i2c_master_bus_add_device(bus, &cfg, &dev));
    else
        ESP_LOGW("board", "No ACK at %02x", address);
    return dev;
}
static bool wr(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t value) {
    uint8_t buf[] = {reg, value};
    return dev && i2c_master_transmit(dev, buf, 2, 12) == ESP_OK;
}
static bool rd(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t *buf, size_t count) {
    return dev && i2c_master_transmit_receive(dev, &reg, 1, buf, count, 12) == ESP_OK;
}
static bool pmu_checked, haptic_playing;
static uint32_t play_started;
bool board_charge_verified(void) { return pmu_checked; }
static bool masked(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t mask, uint8_t value) {
    uint8_t old = 0, check = 0;
    if (!rd(dev, reg, &old, 1))
        return false;
    uint8_t desired = (old & ~mask) | (value & mask);
    if (old != desired && !wr(dev, reg, desired))
        return false;
    return rd(dev, reg, &check, 1) && (check & mask) == (desired & mask);
}
static bool configure_charge(void) {
    i2c_master_dev_handle_t pmu = device(0x34);
    uint8_t chip, ctrl;
    if (!rd(pmu, 3, &chip, 1) || chip != 0x4a || !rd(pmu, 0x18, &ctrl, 1))
        return false;
    // The AXP2101 may already charge at reset. Initial installation uses USB only.
    // Preserve a deliberate pre-existing charger disable, TS state and unrelated rails.
    if (!masked(pmu, 0x18, 0x02, 0) || !masked(pmu, 0x61, 0x0f, 1) || !masked(pmu, 0x62, 0x1f, 4) ||
        !masked(pmu, 0x63, 0x1f, 0x11) || !masked(pmu, 0x64, 0x07, 3) ||
        !masked(pmu, 0x18, 0x02, ctrl)) {
        masked(pmu, 0x18, 0x02, 0);
        return false;
    }
    // 2.06 V1.0: VCI/VDDIO use VCC3V3; ALDO2 enables DSI_PWR_EN through R10.
    // ALDO2 voltage=500mV+28*100mV, enable bit1. Preserve all other rails.
    if (!masked(pmu, 0x93, 0x1f, 28) || !masked(pmu, 0x90, 0x02, 0x02)) {
        masked(pmu, 0x18, 0x02, 0);
        return false;
    }
    ESP_LOGI("board",
             "AXP2101 verified: precharge 25mA, fast 100mA, termination 25mA, CV 4.20V; charger %s",
             (ctrl & 2) ? "enabled" : "disabled");
    return true;
}
static void haptic_disable(void) {
    wr(haptic, 0x0c, 0);
    wr(haptic, 1, 0x40);
    haptic = NULL;
    haptic_playing = false;
}
static bool calibrate(uint8_t coefficients[3]) {
    if (!wr(haptic, 1, 7) || !wr(haptic, 0x1e, 0x20) || !wr(haptic, 0x0c, 1))
        return false;
    for (unsigned i = 0; i < 75; i++) {
        vTaskDelay(pdMS_TO_TICKS(20));
        uint8_t go, status;
        if (!rd(haptic, 0x0c, &go, 1))
            return false;
        if (go & 1)
            continue;
        return rd(haptic, 0, &status, 1) && !(status & 0x0b) && rd(haptic, 0x18, coefficients, 3);
    }
    return false;
}
static bool configure_haptic(bool commission) {
    uint8_t coeff[3] = {0}, status;
    if (!rd(haptic, 0, &status, 1) || (status >> 5) != 7 || !wr(haptic, 1, 0))
        return false;
    vTaskDelay(pdMS_TO_TICKS(2));
    if (!wr(haptic, 0x16, 0x30) || !wr(haptic, 0x17, 0x47) || !wr(haptic, 0x1a, 0xb6) ||
        !masked(haptic, 0x1b, 0x1f, 24) || !wr(haptic, 3, 6) || !wr(haptic, 5, 0))
        return false;
    nvs_handle_t handle;
    if (nvs_open("remote_lra", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    bool ok = false;
    size_t n = sizeof(coeff);
    if (commission) {
        // A failed recalibration must not leave the previous actuator's data available.
        esp_err_t e = nvs_erase_key(handle, "c10100_v1");
        if ((e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) && nvs_commit(handle) == ESP_OK)
            ok = calibrate(coeff) && nvs_set_blob(handle, "c10100_v1", coeff, n) == ESP_OK &&
                 nvs_commit(handle) == ESP_OK;
    } else {
        ok = nvs_get_blob(handle, "c10100_v1", coeff, &n) == ESP_OK && n == sizeof(coeff) &&
             wr(haptic, 0x18, coeff[0]) && wr(haptic, 0x19, coeff[1]) &&
             masked(haptic, 0x1a, 3, coeff[2]);
    }
    nvs_close(handle);
    if (ok)
        ESP_LOGI("board", "DRV2605L mounted-LRA calibration %s",
                 commission ? "completed" : "restored");
    return ok && wr(haptic, 1, 0x40);
}
static bool configure_gyro_bias(bool commission) {
    nvs_handle_t handle;
    if (nvs_open("remote_imu", NVS_READWRITE, &handle) != ESP_OK)
        return false;
    float candidate[3] = {0};
    bool ok = false;
    if (commission) {
        esp_err_t e = nvs_erase_key(handle, "qmi_zero_v1");
        ok = (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) && nvs_commit(handle) == ESP_OK;
        gyro_calibration_t calibration = {0};
        ESP_LOGI("board", "Gyro zero: release keys and leave the remote still for 4 seconds");
        board_outputs(true, false);
        vTaskDelay(pdMS_TO_TICKS(1000));
        for (unsigned i = 0; ok && i < 350 && calibration.count < 240; i++) {
            float a[3], w[3];
            int64_t timestamp;
            int status = board_motion(a, w, &timestamp);
            if (status < 0 || (status > 0 && !gyro_calibration_add(&calibration, a, w)))
                ok = false;
            board_outputs((i / 25) % 2, false);
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        board_outputs(false, false);
        ok = ok && gyro_calibration_finish(&calibration, candidate) &&
             nvs_set_blob(handle, "qmi_zero_v1", candidate, sizeof(candidate)) == ESP_OK &&
             nvs_commit(handle) == ESP_OK;
    } else {
        size_t n = sizeof(candidate);
        ok = nvs_get_blob(handle, "qmi_zero_v1", candidate, &n) == ESP_OK && n == sizeof(candidate);
    }
    nvs_close(handle);
    for (unsigned i = 0; i < 3; i++)
        if (!isfinite(candidate[i]) || fabsf(candidate[i]) > 5)
            ok = false;
    if (ok) {
        memcpy(gyro_bias, candidate, sizeof(gyro_bias));
        ESP_LOGI("board", "Gyro zero %s: %.4f %.4f %.4f dps", commission ? "stored" : "restored",
                 candidate[0], candidate[1], candidate[2]);
    }
    return ok;
}
void board_init(void) {
    ESP_ERROR_CHECK(bsp_i2c_init());
    pmu_checked = configure_charge();
    if (!pmu_checked)
        ESP_LOGE("board", "PMU profile unverified: keep battery disconnected");
    keys = device(0x27);
    if (!wr(keys, 1, 0) || !wr(keys, 2, 0) || !wr(keys, 3, 0x1f))
        keys = NULL;
    imu = device(0x6b);
    uint8_t id = 0;
    if (!rd(imu, 0, &id, 1) || id != 0x05 || !wr(imu, 8, 0) || !wr(imu, 2, 0x40) ||
        !wr(imu, 3, 0x16) || !wr(imu, 4, 0x56) || !wr(imu, 8, 0x83))
        imu = NULL;
    haptic = device(0x5a);
    uint8_t pressed = 0;
    bool commission = board_keys(&pressed) && pressed == 9;
    if (!configure_gyro_bias(pressed == 3))
        ESP_LOGW("board", "Gyro zero unavailable; commission while still with Back+Power at USB startup");
    if (!configure_haptic(commission)) {
        ESP_LOGW("board", "Haptics unavailable; check the fitted LRA and calibration");
        haptic_disable();
    }
    magnetometer_init(bsp_i2c_get_handle());
}
bool board_keys(uint8_t *pressed) {
    uint8_t raw;
    if (!rd(keys, 0, &raw, 1))
        return false;
    *pressed = (~raw) & 0x1f;
    return true;
}
void board_outputs(bool lights, bool beep) {
    int value = (lights ? 0xc0 : 0) | (beep ? 0x20 : 0);
    if (value != output_cache && wr(keys, 1, value))
        output_cache = value;
}
void board_click(void) {
    if (!haptic)
        return;
    if (!haptic_playing) {
        if (!wr(haptic, 1, 0)) {
            haptic_disable();
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (!wr(haptic, 4, 1) || !wr(haptic, 0x0c, 1)) {
        haptic_disable();
        return;
    }
    play_started = esp_timer_get_time() / 1000;
    haptic_playing = true;
}
void board_service_haptic(uint32_t now) {
    if (!haptic_playing || now - play_started < 15)
        return;
    uint8_t go, status;
    if (now - play_started > 350 || !rd(haptic, 0x0c, &go, 1)) {
        haptic_disable();
        return;
    }
    if (go & 1)
        return;
    if (!rd(haptic, 0, &status, 1) || (status & 3) || !wr(haptic, 1, 0x40)) {
        haptic_disable();
        return;
    }
    haptic_playing = false;
}
int board_motion(float accel[3], float gyro[3], int64_t *sample_us) {
    uint8_t raw[12];
    // syncSmpl=1: reading STATUS0 freezes the output until the final gyro byte is read.
    // Both vectors are one coherent sample; host time still has up to one ODR of age.
    uint8_t status;
    if (!rd(imu, 0x2e, &status, 1))
        return -1;
    int64_t started = esp_timer_get_time();
    if (!rd(imu, 0x35, raw, sizeof(raw)))
        return -1;
    if ((status & 3) != 3)
        return 0;
    *sample_us = (started + esp_timer_get_time()) / 2;
    for (int i = 0; i < 3; i++) {
        accel[i] = (int16_t)u16(raw + 2 * i) / 8192.f;
        gyro[i] = (int16_t)u16(raw + 6 + 2 * i) / 64.f;
    }
    return 1;
}
bool board_magnetic(float field[3], int64_t *sample_us) {
    return magnetometer_read(field, sample_us);
}
void board_gyro_bias(float bias[3]) { memcpy(bias, gyro_bias, sizeof(gyro_bias)); }

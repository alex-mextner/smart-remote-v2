#pragma once
#include <stdint.h>
#include <stdbool.h>
void board_init(void);
bool board_keys(uint8_t *pressed);
void board_outputs(bool lights, bool beep);
void board_click(void);
// 1: fresh sample, 0: no new data, -1: transport error.
int board_motion(float acceleration_g[3], float gyro_dps[3], int64_t *sample_us);
bool board_magnetic(float field_uT[3], int64_t *sample_us);
void board_gyro_bias(float bias_dps[3]);

bool board_charge_verified(void);
void board_service_haptic(uint32_t now);

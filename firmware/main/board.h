#pragma once
#include <stdint.h>
#include <stdbool.h>
void board_init(void);
bool board_keys(uint8_t *pressed);
void board_outputs(bool lights, bool beep);
void board_click(void);
bool board_gyro(float xyz[3]);

bool board_charge_verified(void);
void board_service_haptic(uint32_t now);

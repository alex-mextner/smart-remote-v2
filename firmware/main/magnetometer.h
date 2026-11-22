#pragma once
#include "driver/i2c_master.h"
#include <stdbool.h>
#include <stdint.h>
void magnetometer_init(i2c_master_bus_handle_t bus);
bool magnetometer_read(float field_uT[3], int64_t *sample_us);

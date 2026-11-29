#pragma once
#include "wire.h"
#include "link.h"
void radio_init(void);
uint32_t radio_generation(void);
bool radio_send(uint32_t generation, packet_t *packet);
bool radio_receive(uint32_t generation, uint8_t *cmd, uint8_t *bytes, uint8_t *size, uint32_t *age);
bool radio_pose(uint32_t generation, uint32_t session, uint32_t seq, const float q[4], uint8_t quality,
                 uint32_t orientation_epoch, uint32_t sample_uptime_ms);

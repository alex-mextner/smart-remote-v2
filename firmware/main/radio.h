#pragma once
#include "wire.h"
void radio_init(void);
bool radio_joined(void);
bool radio_send(packet_t *packet);
bool radio_receive(uint8_t *cmd, uint8_t *bytes, uint8_t *size, uint32_t *age);
bool radio_pose(uint32_t session, uint32_t seq, const float q[4], uint8_t quality,
                 uint32_t orientation_epoch, uint32_t sample_uptime_ms);

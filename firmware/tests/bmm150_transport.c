#include "vendor/bmm150/bmm150.h"
#include <assert.h>
#include <stdio.h>
static BMM150_INTF_RET_TYPE fail_read(uint8_t reg, uint8_t *data, uint32_t len, void *context) {
    (void)reg;(void)data;(void)len;(void)context;return -1;
}
static BMM150_INTF_RET_TYPE fail_write(uint8_t reg, const uint8_t *data, uint32_t len, void *context) {
    (void)reg;(void)data;(void)len;(void)context;return -1;
}
static void delay(uint32_t period, void *context) {(void)period;(void)context;}
int main(void) {
    uint8_t address=0x13;
    struct bmm150_dev dev={.intf_ptr=&address,.intf=BMM150_I2C_INTF,.read=fail_read,.write=fail_write,.delay_us=delay};
    uint8_t value=19;
    assert(bmm150_get_regs(0x40,&value,1,&dev)==BMM150_E_COM_FAIL);
    assert(value==19);
    assert(bmm150_set_regs(0x4b,&value,1,&dev)==BMM150_E_COM_FAIL);
    struct bmm150_mag_data mag={.x=21,.y=22,.z=23};
    assert(bmm150_read_mag_data(&mag,&dev)==BMM150_E_COM_FAIL);
    assert(mag.x==21 && mag.y==22 && mag.z==23);
    puts("Bosch transport failures propagate without replacing the last magnetic sample");
}

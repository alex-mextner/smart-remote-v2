idf_component_register(SRCS "app.c" "gesture.c" "radio.c" "board.c" "beacon.c" "remote_font.c" "attitude.c" "diagnostics.c" "magnetometer.c" "vendor/bmm150/bmm150.c"
                       INCLUDE_DIRS "." REQUIRES esp_pm bootloader_support bt esp_timer nvs_flash esp_driver_i2c)
target_compile_definitions(${COMPONENT_LIB} PRIVATE BMM150_USE_FLOATING_POINT)

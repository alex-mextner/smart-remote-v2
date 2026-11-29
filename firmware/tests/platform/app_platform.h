#pragma once
/* Host-only boundary for the real app.c. No gesture, scene, link or action
 * implementation is replaced; physical I/O and drawing are unavailable here. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { char text[256]; } lv_obj_t;
typedef struct { int unused; } lv_timer_t;
typedef struct { int x, y; } lv_point_t;
typedef struct { int code; } lv_event_t;
typedef int lv_event_code_t;
typedef struct { int unused; } lv_indev_t;
typedef int lv_font_t;
enum { LV_EVENT_PRESSED=1, LV_EVENT_PRESSING, LV_EVENT_RELEASED, LV_EVENT_PRESS_LOST,
       LV_EVENT_ALL, LV_OBJ_FLAG_HIDDEN=8, LV_OBJ_FLAG_SCROLLABLE=16,
       LV_OBJ_FLAG_CLICKABLE=32, LV_RADIUS_CIRCLE=999, LV_DIR_VER=1,
       LV_SCROLLBAR_MODE_AUTO=1, LV_LABEL_LONG_WRAP=1, LV_TEXT_ALIGN_CENTER=1,
       LV_TEXT_ALIGN_LEFT=2, LV_ANIM_OFF=0, ESP_OK=0 };
#define LV_FONT_DECLARE(name) extern const lv_font_t name
#define ESP_ERROR_CHECK(value) assert((value) == ESP_OK)
#define ESP_LOGE(...) ((void)0)
int64_t esp_timer_get_time(void);
uint32_t esp_random(void);
void esp_restart(void);
lv_obj_t *lv_obj_create(lv_obj_t *parent);
static inline void lv_label_set_text(lv_obj_t *obj, const char *text) {
    if (obj) snprintf(obj->text, sizeof(obj->text), "%s", text);
}
static inline void lv_label_set_text_static(lv_obj_t *obj, const char *text) {
    lv_label_set_text(obj, text);
}
static inline lv_obj_t *lv_label_create(lv_obj_t *p) { return lv_obj_create(p); }
static inline lv_obj_t *lv_screen_active(void) { return lv_obj_create(NULL); }
static inline int lv_color_hex(uint32_t color) { return (int)color; }
static inline lv_event_code_t lv_event_get_code(lv_event_t *e) { return e->code; }
static inline lv_indev_t *lv_indev_active(void) { return NULL; }
static inline void lv_indev_get_point(lv_indev_t *i, lv_point_t *p) { (void)i; *p=(lv_point_t){0}; }
static inline void *lv_display_get_default(void) { return NULL; }
static inline int lv_display_get_horizontal_resolution(void *d) { (void)d; return 410; }
static inline int lv_display_get_vertical_resolution(void *d) { (void)d; return 502; }
static inline void *bsp_display_start(void) { return (void *)1; }
static inline int bsp_display_brightness_set(int level) { (void)level; return ESP_OK; }
static inline int nvs_flash_init(void) { return ESP_OK; }
static inline void bootloader_random_enable(void) {}
static inline void bootloader_random_disable(void) {}
static inline void lvgl_port_lock(int wait) { (void)wait; }
static inline void lvgl_port_unlock(void) {}
static inline void lv_timer_create(void (*cb)(lv_timer_t *), int period, void *arg) {
    (void)cb; (void)period; (void)arg;
}
static inline void lv_obj_add_event_cb(lv_obj_t *o, void (*cb)(lv_event_t *), int event, void *arg) {
    (void)o; (void)cb; (void)event; (void)arg;
}
#define STUB2(name) static inline void name(lv_obj_t *o, int a) { (void)o; (void)a; }
#define STUB3(name) static inline void name(lv_obj_t *o, int a, int b) { (void)o; (void)a; (void)b; }
STUB2(lv_obj_remove_flag)
STUB2(lv_obj_add_flag)
STUB2(lv_obj_set_width)
STUB2(lv_obj_set_scroll_dir)
STUB2(lv_obj_set_scrollbar_mode)
STUB2(lv_label_set_long_mode)
STUB3(lv_obj_set_pos)
STUB3(lv_obj_set_size)
STUB3(lv_obj_set_style_bg_color)
STUB3(lv_obj_set_style_radius)
STUB3(lv_obj_set_style_border_color)
STUB3(lv_obj_set_style_text_color)
STUB3(lv_obj_set_style_text_align)
STUB3(lv_obj_scroll_to_y)
#undef STUB2
#undef STUB3
static inline void lv_obj_set_style_text_font(lv_obj_t *o, const lv_font_t *f, int sel) {
    (void)o; (void)f; (void)sel;
}

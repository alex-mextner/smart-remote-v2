#include "actions.h"
#include "scene.h"
#include "text_snapshot.h"
#include "attitude.h"
#include "diagnostics.h"
#include "board.h"
#include "radio.h"
#include "bsp/esp-bsp.h"
#include "bsp/display.h"
#include "bootloader_random.h"
#include "esp_lvgl_port.h"
#include "esp_random.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "nvs_flash.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

LV_FONT_DECLARE(remote_font);
void beacon_init(void);
void beacon_enable(bool enabled);
static gesture_t g;
static link_sync_t link_state;
static staging_t staging;
static scene_t active;
static selection_request_t pending_selection;
static bool confirm_pending;
static uint32_t session, seq, pose_seq, latest_control, activity, last_hello, find_until, last_find;
static uint32_t last_sent, last_ack, haptic_time;
static char measured[64], document[TEXT_CAPACITY + 1];
static text_snapshot_t text_staging;
static uint16_t page_slot;
static bool page_ready;
static int ui_width, ui_height;
static target_t last_recipient, held_target, voice_target;
static bool voice_active, voice_stop_pending;
static uint32_t voice_stop_attempt;
static bool scene_conflict, recovery_timing, recovery_armed;
static uint32_t recovery_started;
static uint8_t held, raw_keys, chosen;
static uint32_t raw_since, back_since;
static bool back_menu, picker, scroll_mode, browser_active, ring,
                               physical_fault;
static lv_obj_t *title, *status, *state_label, *footer, *disc, *guides, *swatches[4], *list_scroll,
    *list_text;
static lv_point_t origin, point;
static const char *status_text = "Waiting for Zigbee";
static attitude_t attitude;
static uint32_t now_ms(void) { return esp_timer_get_time() / 1000; }
static void describe(void) {
    const char *label =
        (active.count && link_state.ready) ? active.entries[chosen].label : "Waiting for targets";
    lv_label_set_text(title, label);
    lv_label_set_text(status,
                      board_charge_verified() ? status_text : "PMU fault: disconnect battery");
    lv_label_set_text(state_label, measured);
    bool plant_pages = g.target.kind == 4 && page_ready && page_slot == g.target.slot;
    if (plant_pages && !picker)
        lv_obj_remove_flag(list_scroll, LV_OBJ_FLAG_HIDDEN);
    else
        lv_obj_add_flag(list_scroll, LV_OBJ_FLAG_HIDDEN);
    lv_label_set_text(guides, picker               ? "<     Select target     >"
                              : g.target.kind == 3 ? "Brightness\n\n<  White tone  >\n\nBrightness"
                              : g.target.kind == 4 || g.target.kind == 5
                                  ? "Info"
                                  : "Up\n\nLeft     OK     Right\n\nDown");
    for (int i = 0; i < 4; i++) {
        if (allowed(g.target, COLOR) && !picker)
            lv_obj_remove_flag(swatches[i], LV_OBJ_FLAG_HIDDEN);
        else
            lv_obj_add_flag(swatches[i], LV_OBJ_FLAG_HIDDEN);
    }
    lv_label_set_text(footer, scene_conflict && !link_state.ready
                                  ? (recovery_armed ? "Release all buttons to resync"
                                                    : "Hold Back + Voice 3s to resync")
                              : plant_pages && !picker     ? "<       Info       >"
                              : picker                   ? "Tap left / right to choose"
                              : allowed(g.target, COLOR) ? ""
                              : allowed(g.target, MUTE) ? (browser_active ? "Unmute         Pointer"
                                                                          : "Unmute         Scroll")
                                                        : "Target menu: hold Back");
}
static void send_action(target_t target, enum action a, int x, int y) {
    bool retrying_stop = a == VOICE_STOP && voice_stop_pending;
    if (a == VOICE_STOP) {
        if (!voice_active)
            return;
        // End only the original press, even if the host has changed its scene.
        target = voice_target;
        voice_stop_pending = true;
        voice_stop_attempt = now_ms();
    } else if (a == VOICE_START && voice_active)
        return;
    if (a == VOLUME && target.kind == 2) {
        a = x > 0 ? UP : DOWN;
        x = 0;
    }
    if ((!link_state.ready && !(scene_conflict && a == VOICE_STOP)) ||
        !link_current(link_state.generation, radio_generation()) ||
        !allowed(target, a))
        return;
    if (a == POINTER && scroll_mode) {
        a = SCROLL;
        x = (x > 0) - (x < 0);
        y = (y > 0) - (y < 0);
    }
    uint16_t ttl = a == POINTER || a == SCROLL ? 100 : 600;
    if (seq == UINT32_MAX)
        esp_restart();
    packet_t f = {1, session, ++seq, target.revision, target.slot, a, 0, x, y, ttl, now_ms()};
    if (a != POINTER && a != SCROLL && !retrying_stop) {
        board_click();
        haptic_time = now_ms();
    }
    if (radio_send(link_state.generation, &f)) {
        if (a == VOICE_START) {
            voice_target = target;
            voice_active = true;
        } else if (a == VOICE_STOP) {
            voice_active = voice_stop_pending = false;
            voice_target = (target_t){0};
        }
        last_sent = f.sequence;
        last_recipient = target;

        if (!scene_conflict)
            status_text = "Sent";
    } else if (!scene_conflict)
        status_text = "Radio busy / unavailable";
    describe();
}
static void select_index(uint8_t index) {
    if (!link_state.ready || index >= active.count || held || !select_target(&g, active.entries[index].target))
        return;
    measured[0] = 0;
    browser_active = false;
    chosen = index;
    pending_selection.slot = 0;
    confirm_pending = true;
    send_action(g.target, SELECT, 0, 0);
    describe();
}
static void apply_scene(void) {
    if (link_state.ready && active.revision == staging.map.revision) {
        if (scene_crc(&active) == staging.crc)
            confirm_pending = true;
        return;
    }
    if (voice_active)
        send_action(voice_target, VOICE_STOP, 0, 0);
    scene_conflict = recovery_timing = recovery_armed = false;
    pending_selection.slot = 0;
    confirm_pending = true;
    uint16_t old_slot = g.target.slot;
    measured[0] = 0;
    browser_active = false;
    active = staging.map;
    chosen = 0;
    for (int i = 0; i < active.count; i++)
        if (active.entries[i].target.slot == old_slot)
            chosen = i;
    page_ready = false;
    text_staging = (text_snapshot_t){0};
    link_state.ignore_touch = g.touch || link_state.ignore_touch;
    g = (gesture_t){.emit = send_action, .target = active.entries[chosen].target};
    // Require an all-up reading after commit, including presses still in debounce.
    link_state.keys_armed = false;
    raw_since = now_ms();
    held_target = (target_t){0};
    picker = false;
    link_state.ready = true;
    status_text = "Ready";
    describe();
}
static void controls(uint32_t now) {
    uint8_t cmd, bytes[66], n;
    uint32_t age;
    while (radio_receive(link_state.generation, &cmd, bytes, &n, &age)) {
        if (cmd == 4) {
            if (!link_state.ready || age >= TEXT_TIMEOUT_MS || n < 18)
                continue;
            uint16_t slot = u16(bytes + 9);
            bool exists = false;
            for (int i = 0; i < active.count; i++)
                if (active.entries[i].target.slot == slot &&
                    active.entries[i].target.kind == 4)
                    exists = true;
            if (!exists)
                continue;
            if (text_snapshot_part(&text_staging, session, active.revision, bytes, n, now)) {
                text_snapshot_commit(&text_staging, document);
                lv_label_set_text_static(list_text, document);
                lv_obj_scroll_to_y(list_scroll, 0, LV_ANIM_OFF);
                page_ready = true;
                page_slot = slot;
                describe();
            }
            continue;
        }
        if (cmd == 2) {
            if (link_accepts_manifest(&link_state) && age < 10000 &&
                scene_part(&staging, session, bytes, n, now)) {
                if (staging.map.revision > active.revision ||
                    (staging.map.revision == active.revision && scene_crc(&active) == staging.crc))
                    apply_scene();
                else if (!scene_conflict) {
                    // A restored gateway cannot authorize a revision rollback in
                    // this boot session. Require an explicit fresh handshake;
                    // duplicate conflicts must not replace an armed recovery hint.
                    if (voice_active)
                        send_action(voice_target, VOICE_STOP, 0, 0);
                    // The gateway may have remapped the old slots even while
                    // already ready. Retain the table only for anti-rollback.
                    link_state.ready = link_state.keys_armed = false;
                    link_state.ignore_touch = link_state.ignore_touch || g.touch;
                    g = (gesture_t){.emit = send_action, .target.slot = g.target.slot};
                    pending_selection.slot = 0;
                    confirm_pending = picker = browser_active = page_ready = ring = false;
                    text_staging = (text_snapshot_t){0};
                    measured[0] = document[0] = 0;
                    held_target = last_recipient = (target_t){0};
                    last_sent = last_ack = 0;
                    raw_since = now;
                    scene_conflict = true;
                    status_text = "Scene revision conflict";
                    describe();
                }
            }
            continue;
        }
        packet_t f;
        if (!link_state.ready || !decode(&f, bytes, n) || f.session != session || f.flags ||
            age >= f.ttl)
            continue;
        if (f.kind == 2 && !f.y && f.action == STATE && f.sequence == last_sent &&
            f.sequence != last_ack && f.slot == last_recipient.slot &&
            f.revision == last_recipient.revision && f.x >= 0 && f.x <= 2) {
            last_ack = f.sequence;
            status_text = f.x == 0   ? "Gateway accepted"
                          : f.x == 1 ? "Gateway rejected"
                                     : "Gateway failed";
            describe();
            continue;
        }
        if (f.kind != 3 || f.sequence <= latest_control)
            continue;
        if (f.action == STATE && f.revision == active.revision && f.slot &&
            f.slot == g.target.slot) {
            if (f.x == -1) {
                browser_active = g.target.kind == 1 && f.y >= 0 && f.y <= 15 && (f.y & 8);
                snprintf(measured, sizeof(measured), "Reading unavailable");
                latest_control = f.sequence;
                describe();
                continue;
            }
            static const char *const hvac_modes[] = {"Off", "Heat", "Cool", "Auto", "Fan", "Dry"};
            static const char *const vacuum_modes[] = {"Idle", "Cleaning", "Returning", "Docked",
                                                       "Paused"};
            switch (g.target.kind) {
            case 1:
                if (f.x < 0 || f.x > 100 || f.y < 0 || f.y > 15)
                    continue;
                browser_active = (f.y & 8) != 0;
                snprintf(measured, sizeof(measured), "Volume %d%%  %s", f.x,
                         (f.y & 1)   ? "Muted"
                         : (f.y & 2) ? "Playing"
                         : (f.y & 4) ? "On"
                                     : "Off");
                break;
            case 2:
                if (f.y < 0 || f.y > 5)
                    continue;
                snprintf(measured, sizeof(measured), "%.1f °C  %s", f.x / 10.0, hvac_modes[f.y]);
                break;
            case 3:
                if (f.x < 0 || f.x > 100 || f.y < 0)
                    continue;
                snprintf(measured, sizeof(measured), "%d%%  %d K", f.x, f.y);
                break;
            case 4:
                if (f.x < 0 || f.y < 0 || f.y > f.x)
                    continue;
                snprintf(measured, sizeof(measured), "%d nearby  %d stale", f.x, f.y);
                break;
            case 5:
                if (f.x < 0 || f.x > 100 || f.y < 0 || f.y > 4)
                    continue;
                snprintf(measured, sizeof(measured), "Battery %d%%  %s", f.x, vacuum_modes[f.y]);
                break;
            default:
                continue;
            }
            latest_control = f.sequence;
            describe();
        } else if (f.action == FIND && !f.y && f.x >= 1 && f.x <= 30 && !f.slot) {
            latest_control = f.sequence;
            find_until = now + 1000 * f.x;
            last_find = now - 500;
        } else if (f.action == FIND_STOP && !f.y && !f.slot && !f.x) {
            latest_control = f.sequence;
            find_until = 0;
        } else if (f.action == SELECT && f.revision == active.revision) {
            uint32_t expected_epoch = (uint16_t)f.x | ((uint32_t)(uint16_t)f.y << 16);
            if (expected_epoch &&
                (expected_epoch != attitude.orientation_epoch || f.ttl > 100 ||
                 now - f.uptime >= f.ttl))
                continue;
            for (int i = 0; i < active.count; i++)
                if (active.entries[i].target.slot == f.slot) {
                    latest_control = f.sequence;
                    pending_selection = (selection_request_t){.slot = f.slot,
                        .revision = f.revision, .orientation_epoch = expected_epoch,
                        .pose_uptime = f.uptime, .ttl = f.ttl};
                    break;
                }
        }
    }
}
static float angle(lv_point_t p) { return atan2f(p.y - 215, p.x - 184) * 57.2957795f; }
static void touch(lv_event_t *ev) {
    lv_event_code_t event = lv_event_get_code(ev);
    if (event != LV_EVENT_PRESSED && event != LV_EVENT_PRESSING && event != LV_EVENT_RELEASED &&
        event != LV_EVENT_PRESS_LOST)
        return;
    lv_indev_t *in = lv_indev_active();
    if (!in)
        return;
    lv_indev_get_point(in, &point);
    // Gesture coordinates use a stable logical canvas on every supported panel.
    point.x = point.x * 368 / ui_width;
    point.y = point.y * 448 / ui_height;
    uint32_t now = now_ms();
    activity = now;
    if (event == LV_EVENT_PRESSED) {
        if (!link_touch_press(&link_state, held || raw_keys || g.side))
            return;
        g.tap_pending = false;
        origin = point;
        float radius = hypotf(point.x - 184, point.y - 215);
        ring = !picker &&
               (allowed(g.target, VOLUME) || (g.target.kind == 2 && allowed(g.target, UP))) &&
               radius >= 82 && radius <= 145;
        if (ring)
            ring_down(&g, angle(point), now);
        else
            g.touch = true;
    } else if (event == LV_EVENT_PRESSING) {
        if (!link_state.ignore_touch && ring && hypotf(point.x - 184, point.y - 215) >= 55)
            ring_move(&g, angle(point), now);
    } else {
        if (link_state.ignore_touch) {
            link_state.ignore_touch = false;
            return;
        }
        if (!g.touch)
            return;
        g.touch = false;
        if (event == LV_EVENT_PRESS_LOST)
            return;
        int dx = point.x - origin.x, dy = point.y - origin.y;
        if (picker) {
            int offset = point.x < 184 ? active.count - 1 : 1;
            picker = false;
            select_index((chosen + offset) % active.count);
        } else if (origin.y < 70) {
            picker = true;
            describe();
        } else if (origin.y > 365 && abs(dx) < 25 && abs(dy) < 25) {
            if (g.target.kind == 4 && page_ready) {
                if (point.x < 122)
                    send_action(g.target, TEXT_PAGE, -1, 0);
                else if (point.x >= 246)
                    send_action(g.target, TEXT_PAGE, 1, 0);
                else
                    send_action(g.target, INFO, 0, 0);
            } else if (allowed(g.target, COLOR))
                send_action(g.target, COLOR, point.x / 92, 0);
            else if (allowed(g.target, MUTE) && point.x < 184)
                send_action(g.target, MUTE, 0, 0);
        } else if (ring && (g.samples > 1 || g.muted))
            return;
        else if (abs(dx) > 24 || abs(dy) > 24)
            swipe(&g, dx, dy);
        else {
            int x = point.x - 184, y = point.y - 215;
            if (g.target.kind == 3 && abs(x) < 46 && abs(y) < 46)
                send_action(g.target, POWER, 0, 0);
            else if (g.target.kind == 4 || g.target.kind == 5 ||
                     (g.target.kind == 2 && abs(x) < 46 && abs(y) < 46))
                send_action(g.target, INFO, 0, 0);
            else if (abs(x) < 46 && abs(y) < 46)
                send_action(g.target, OK, 0, 0);
            else
                swipe(&g, x, y);
        }
    }
}
static void key_edges(uint8_t keys, uint32_t now) {
    uint8_t changed = keys ^ held;
    if (keys && !held)
        held_target = g.target;
    held = keys;
    if (!link_key_edges(&link_state, held))
        return;
    if (changed)
        activity = now;
    if (changed & 16) {
        if (keys & 16) {
            if (allowed(held_target, POINTER)) {
                scroll_mode = !(held_target.kind == 1 && browser_active);
                side_down(&g, now);
            }
        } else
            side_up(&g, now);
    }
    if (changed & 1) {
        if (keys & 1) {
            back_since = now;
            back_menu = false;
        } else if (!back_menu)
            send_action(held_target, BACK, 0, 0);
    }
    if (changed & keys & 2)
        send_action(held_target, POWER, 0, 0);
    if (changed & 4)
        send_action(held_target, keys & 4 ? VOICE_START : VOICE_STOP, 0, 0);
    if (changed & keys & 8)
        send_action(held_target, PLAY, 0, 0);
}
static void update_keys(uint32_t now) {
    uint8_t raw;
    if (!board_keys(&raw)) {
        if (link_state.keys_armed && (held & 4))
            send_action(held_target, VOICE_STOP, 0, 0);
        held = raw_keys = 0;
        g.side = g.tap_pending = false;
        link_state.keys_armed = false;
        physical_fault = true;
        return;
    }
    if (physical_fault) {
        physical_fault = false;
        link_state.keys_armed = false;
        raw_since = now;
    }
    if (raw != raw_keys) {
        raw_since = now;
        raw_keys = raw;
    }
    // Suppress cursor output at the first electrical release, before debounce.
    if ((held & 16) && !(raw & 16)) {
        g.dx = g.dy = 0;
    }
    if (now - raw_since >= 18 && (raw != held || !link_state.keys_armed))
        key_edges(raw, now);
    if (held & 1 && link_state.keys_armed && !back_menu && !g.side && !g.touch && now - back_since >= 700) {
        back_menu = picker = true;
        describe();
    }
}
static void motion(uint32_t now) {
    static uint32_t last_pose;
    static int64_t last_sample_us;
    static uint8_t continuity_reports;
    float acceleration[3], raw_rates[3];
    int64_t sample_us;
    int sample_result = board_motion(acceleration, raw_rates, &sample_us);
    if (sample_result <= 0) {
        if (sample_result < 0 && attitude.initialized) {
            attitude_discontinuity(&attitude);
            continuity_reports = 3;
            if (!attitude.orientation_epoch)
                esp_restart();
        }
        return;
    }
    float dt = last_sample_us ? (sample_us - last_sample_us) * .000001f : .012f;
    last_sample_us = sample_us;
    diagnostics_imu(session, sample_us, acceleration, raw_rates);
    bool bias_allowed = !g.side && !g.touch && !held && !find_until &&
                        now - haptic_time > 120;
    if (!attitude_update(&attitude, acceleration, raw_rates, dt, bias_allowed)) {
        if (attitude.initialized) {
            continuity_reports = 3;
            if (!attitude.orientation_epoch)
                esp_restart();
        }
        return;
    }
    const float *w = attitude.rates;
    if (!find_until && now - haptic_time > 120 && fabsf(w[0]) + fabsf(w[1]) + fabsf(w[2]) > 40)
        activity = now;
    if (g.side && (raw_keys & 16)) {
        if (now - haptic_time < 35)
            return;
        side_rotation(&g, attitude.q, w, dt, now);
    } else if (!g.side && link_state.ready && now - last_pose >= 200) {
        if (pose_seq == UINT32_MAX)
            esp_restart();
        if (radio_pose(link_state.generation, session, ++pose_seq, attitude.q, continuity_reports ? 0 : 1,
                       attitude.orientation_epoch, (uint32_t)(sample_us / 1000))) {
            if (continuity_reports)
                continuity_reports--;
            last_pose = now;
        }
    }
}
static void update_selection(void) {
    uint8_t index;
    if (resolve_selection(&pending_selection, &active,
                          held || raw_keys || g.touch || g.side || link_state.ignore_touch,
                          attitude.orientation_epoch, now_ms(), &index)) {
        if (index != chosen) {
            measured[0] = 0;
            browser_active = false;
        }
        chosen = index;
        select_target(&g, active.entries[index].target);
        confirm_pending = true;
        describe();
    }
    if (confirm_pending && link_state.ready && (link_state.generation & 1u)) {
        if (seq == UINT32_MAX)
            esp_restart();
        packet_t f = {.kind = 4,
                      .session = session,
                      .sequence = seq + 1,
                      .revision = g.target.revision,
                      .slot = g.target.slot,
                      .action = STATE,
                      .x = 2,
                      .ttl = 5000,
                      .uptime = now_ms()};
        if (radio_send(link_state.generation, &f)) {
            seq = f.sequence;
            confirm_pending = false;
        }
    }
}
static void list_interaction(lv_event_t *ev) {
    lv_event_code_t event = lv_event_get_code(ev);
    if (event == LV_EVENT_PRESSED) {
        activity = now_ms();
        g.tap_pending = false;
        if (link_touch_press(&link_state, held || raw_keys || g.side))
            g.touch = true;
    } else if (event == LV_EVENT_RELEASED || event == LV_EVENT_PRESS_LOST) {
        g.touch = false;
        link_state.ignore_touch = false;
    }
}
static void recover_scene(uint32_t now) {
    if (link_state.ready || !scene_conflict || physical_fault) {
        bool was_armed = recovery_armed;
        recovery_timing = recovery_armed = false;
        if (was_armed && scene_conflict && !link_state.ready) {
            status_text = "Scene revision conflict";
            describe();
        }
        return;
    }
    if (recovery_armed) {
        // Wait for both the raw and debounced all-up state. A failed I2C read
        // cannot masquerade as a release; no commissioning chord survives reboot.
        if (!raw_keys && !held && !g.touch && !link_state.ignore_touch) {
            recovery_armed = false;
            esp_restart();
        }
    } else if (raw_keys == (1u | 4u) && held == (1u | 4u) &&
               !g.touch && !link_state.ignore_touch) { // Back + Voice, no extra key.
        if (!recovery_timing) {
            recovery_timing = true;
            recovery_started = now;
        }
        if (now - recovery_started >= 3000) {
            recovery_timing = false;
            recovery_armed = true;
            status_text = "Resync requested";
            describe();
        }
    } else
        recovery_timing = false;
}
static void poll(lv_timer_t *timer) {
    (void)timer;
    uint32_t now = now_ms();
    board_service_haptic(now);
    if (link_observe(&link_state, radio_generation())) {
        // The SDK owns commissioning. Invalidate only application state here.
        link_state.ignore_touch = link_state.ignore_touch || g.touch;
        g = (gesture_t){.emit = send_action, .target.slot = g.target.slot};
        staging = (staging_t){0};
        scene_conflict = recovery_timing = recovery_armed = false;
        pending_selection.slot = 0;
        confirm_pending = picker = browser_active = page_ready = ring = false;
        text_staging = (text_snapshot_t){0};
        measured[0] = document[0] = 0;
        held_target = last_recipient = (target_t){0};
        // An accepted reconnect HELLO closes the host's original press. A STOP
        // from the invalidated radio generation must not leak into the new link.
        voice_active = voice_stop_pending = false;
        voice_target = (target_t){0};
        last_sent = last_ack = find_until = 0;
        last_hello = now - 2000;
        status_text = (link_state.generation & 1u) ? "Syncing targets" : "Waiting for Zigbee";
        describe();
    }
    controls(now);
    update_keys(now);
    recover_scene(now);
    if (voice_stop_pending && now - voice_stop_attempt >= 50)
        send_action(voice_target, VOICE_STOP, 0, 0);
    beacon_enable(!(raw_keys & 16) && !g.side && (link_state.generation & 1u));
    motion(now);
    side_tick(&g, (raw_keys & 16) != 0, now);
    update_selection();
    static uint32_t last_magnetic;
    if (!g.side && now - last_magnetic >= 100 && now - haptic_time > 200) {
        float field[3];
        int64_t sample_us;
        if (board_magnetic(field, &sample_us))
            diagnostics_mag(session, sample_us, field);
        last_magnetic = now;
    }
    if (!link_state.ready && !scene_conflict && (link_state.generation & 1u) &&
        now - last_hello >= 2000) {
        packet_t hello = {
            .kind = 4, .session = session, .action = STATE, .x = 1, .ttl = 5000, .uptime = now};
        if (radio_send(link_state.generation, &hello))
            link_state.hello_sent = true;
        last_hello = now;
    }
    bool finding = find_until && (int32_t)(find_until - now) > 0;
    if (!finding)
        find_until = 0;
    if (finding && now - last_find >= 600) {
        board_click();
        last_find = now;
        haptic_time = now;
    }
    static int brightness = -1;
    int level = held || g.touch || now - activity < 18000 ? 45 : 3;
    if (level != brightness && bsp_display_brightness_set(level) == ESP_OK)
        brightness = level;
    board_outputs(now - activity < 3000, finding && now - last_find < 160);
}
static int sx(int value) { return value * ui_width / 368; }
static int sy(int value) { return value * ui_height / 448; }
static void position(lv_obj_t *object, int x, int y) {
    lv_obj_set_pos(object, sx(x), sy(y));
}
static void dimensions(lv_obj_t *object, int width, int height) {
    lv_obj_set_size(object, sx(width), sy(height));
}
static lv_obj_t *label(lv_obj_t *parent, int x, int y, int width) {
    lv_obj_t *obj = lv_label_create(parent);
    lv_obj_set_width(obj, sx(width));
    lv_obj_set_style_text_font(obj, &remote_font, 0);
    position(obj, x, y);
    lv_obj_set_style_text_align(obj, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(0xffffff), 0);
    return obj;
}
void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    bootloader_random_enable();
    do {
        session = esp_random();
    } while (!session);
    bootloader_random_disable();
    board_init();
    board_gyro_bias(attitude.bias);
    // Commissioning chords held across boot must never become device actions.
    if (!board_keys(&held))
        held = 0;
    raw_keys = held;
    link_state.keys_armed = false;
    raw_since = now_ms();
    radio_init();
    beacon_init();
    if (!bsp_display_start()) {
        ESP_LOGE("app", "Display initialization failed");
        return;
    }
    lvgl_port_lock(0);
    ui_width = lv_display_get_horizontal_resolution(lv_display_get_default());
    ui_height = lv_display_get_vertical_resolution(lv_display_get_default());
    lv_obj_t *screen = lv_screen_active();
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x080808), 0);
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(screen, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(screen, touch, LV_EVENT_ALL, NULL);
    title = label(screen, 18, 28, 332);
    status = label(screen, 18, 58, 332);
    disc = lv_obj_create(screen);
    int diameter = sx(264) < sy(264) ? sx(264) : sy(264);
    lv_obj_set_size(disc, diameter, diameter);
    lv_obj_set_pos(disc, sx(184) - diameter / 2, sy(215) - diameter / 2);
    lv_obj_set_style_radius(disc, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(disc, lv_color_hex(0x161616), 0);
    lv_obj_set_style_border_color(disc, lv_color_hex(0xe4e4e4), 0);
    lv_obj_remove_flag(disc, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    guides = label(screen, 65, 170, 238);
    list_scroll = lv_obj_create(screen);
    dimensions(list_scroll, 324, 242);
    position(list_scroll, 22, 92);
    lv_obj_set_scroll_dir(list_scroll, LV_DIR_VER);
    lv_obj_set_scrollbar_mode(list_scroll, LV_SCROLLBAR_MODE_AUTO);
    lv_obj_set_style_bg_color(list_scroll, lv_color_hex(0x161616), 0);
    lv_obj_add_event_cb(list_scroll, list_interaction, LV_EVENT_ALL, NULL);
    list_text = label(list_scroll, 0, 0, 278);
    lv_label_set_long_mode(list_text, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(list_text, LV_TEXT_ALIGN_LEFT, 0);
    state_label = label(screen, 12, 342, 344);
    footer = label(screen, 12, 378, 344);
    const uint32_t colors[] = {0xffa050, 0xff4646, 0x4678ff, 0x9646ff};
    for (int i = 0; i < 4; i++) {
        swatches[i] = lv_obj_create(screen);
        dimensions(swatches[i], 60, 40);
        position(swatches[i], 16 + 92 * i, 370);
        lv_obj_set_style_bg_color(swatches[i], lv_color_hex(colors[i]), 0);
        lv_obj_remove_flag(swatches[i], LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    }
    g.emit = send_action;
    describe();
    lv_timer_create(poll, 12, NULL);
    lvgl_port_unlock();
}

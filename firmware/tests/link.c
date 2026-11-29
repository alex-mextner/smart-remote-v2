#include "link.h"
#include <assert.h>
#include <stdio.h>

static void input_across_resync(void) {
    link_sync_t app = {0};
    link_observe(&app, 1);
    app.ready = true;
    assert(!link_key_edges(&app, 0));
    assert(link_key_edges(&app, 4));
    link_observe(&app, 3);
    assert(!link_key_edges(&app, 4));
    assert(!link_touch_press(&app, false));
    app.ready = true;
    assert(!link_key_edges(&app, 4));
    assert(!link_key_edges(&app, 0));  // Swallow the release of Voice.
    assert(link_key_edges(&app, 4));
    assert(!link_touch_press(&app, false));
    app.ignore_touch = false;  // LVGL release / press-lost.
    assert(link_touch_press(&app, false));
    // A contact already active when the link changed is held until release.
    app.ignore_touch = true;
    link_observe(&app, 5);
    app.ready = true;
    assert(!link_touch_press(&app, false));
}

int main(void) {
    link_sync_t app = {0};
    uint32_t first = link_signal(0, true);
    assert(link_observe(&app, first));
    assert(!link_accepts_manifest(&app));
    app.hello_sent = true;
    assert(link_accepts_manifest(&app));
    app.ready = true;
    assert(!link_observe(&app, first) && app.ready);

    uint32_t left = link_signal(first, false);
    uint32_t rejoined = link_signal(left, true);
    assert(!link_current(first, rejoined));  // Queued downlink or delayed transmit.
    assert(!link_current(left, left));       // No dispatch while unjoined.
    assert(link_observe(&app, rejoined));    // Both signals occurred between polls.
    assert(!app.ready && !link_accepts_manifest(&app));
    app.hello_sent = true;
    assert(link_accepts_manifest(&app) && link_current(app.generation, rejoined));
    assert(link_observe(&app, link_signal(rejoined, true))); // Explicit SDK rejoin.
    assert(!app.ready && !link_accepts_manifest(&app));
    assert(link_observe(&app, link_signal(app.generation, false)));
    assert(!link_accepts_manifest(&app));
    input_across_resync();
    puts("radio link lifecycle, rejoin synchronization and generation guards passed");
}

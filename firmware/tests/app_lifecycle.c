/* Compile the production application, replacing only hardware/SDK boundaries. */
#include "../main/app.c"
#include <assert.h>
#include <stdlib.h>

const lv_font_t remote_font = 0;
static lv_obj_t objects[24];
static unsigned object_count, restarted, emitted_count;
static uint32_t fake_now=1000, fake_generation=1;
static uint8_t physical_keys;
static bool keys_ok=true, reject_voice_stop, reject_voice_start, beep_output;
static packet_t emitted[128];
typedef struct { uint8_t command, length, bytes[66]; uint32_t generation; } queued_t;
static queued_t queued[16];
static unsigned queue_read, queue_write;

int64_t esp_timer_get_time(void) { return (int64_t)fake_now * 1000; }
uint32_t esp_random(void) { return 81; }
void esp_restart(void) { restarted++; }
lv_obj_t *lv_obj_create(lv_obj_t *parent) {
    (void)parent;
    assert(object_count < sizeof(objects)/sizeof(objects[0]));
    return &objects[object_count++];
}
void board_init(void) {}
bool board_keys(uint8_t *keys) { *keys=physical_keys; return keys_ok; }
void board_outputs(bool lights, bool beep) { (void)lights; beep_output=beep; }
void board_click(void) {}
int board_motion(float a[3], float w[3], int64_t *at) { (void)a; (void)w; (void)at; return 0; }
bool board_magnetic(float f[3], int64_t *at) { (void)f; (void)at; return false; }
void board_gyro_bias(float b[3]) { memset(b,0,3*sizeof(*b)); }
bool board_charge_verified(void) { return true; }
void board_service_haptic(uint32_t now) { (void)now; }
void diagnostics_imu(uint32_t boot, int64_t at, const float a[3], const float w[3]) {
    (void)boot; (void)at; (void)a; (void)w;
}
void diagnostics_mag(uint32_t boot, int64_t at, const float f[3]) { (void)boot; (void)at; (void)f; }
void beacon_init(void) {}
void beacon_enable(bool enable) { (void)enable; }
void radio_init(void) {}
uint32_t radio_generation(void) { return fake_generation; }
bool radio_send(uint32_t expected, packet_t *p) {
    if (!link_current(expected,fake_generation) ||
        (p->action==VOICE_STOP && reject_voice_stop) ||
        (p->action==VOICE_START && reject_voice_start)) return false;
    assert(emitted_count < sizeof(emitted)/sizeof(emitted[0]));
    emitted[emitted_count++]=*p;
    return true;
}
bool radio_pose(uint32_t generation, uint32_t boot, uint32_t sequence, const float q[4],
                uint8_t quality, uint32_t epoch, uint32_t uptime) {
    (void)generation; (void)boot; (void)sequence; (void)q; (void)quality; (void)epoch; (void)uptime;
    return false;
}
bool radio_receive(uint32_t expected, uint8_t *command, uint8_t *bytes, uint8_t *length, uint32_t *age) {
    if (!link_current(expected,fake_generation)) return false;
    while (queue_read<queue_write) {
        queued_t *p=&queued[queue_read++];
        if (p->generation!=expected) continue;
        *command=p->command; *length=p->length; *age=0;
        memcpy(bytes,p->bytes,p->length);
        return true;
    }
    queue_read=queue_write=0;
    return false;
}
static void enqueue(uint8_t command, const uint8_t *bytes, uint8_t n) {
    assert(queue_write < sizeof(queued)/sizeof(queued[0]));
    queued_t *p=&queued[queue_write++];
    p->command=command; p->length=n; p->generation=fake_generation;
    memcpy(p->bytes,bytes,n);
}
static void manifest(uint32_t boot, uint32_t revision, bool changed) {
    /* CRC values independently calculated with Python zlib over the wire entry. */
    const char *name=changed ? "Projector" : "TV";
    uint16_t slot=changed ? 9 : 7;
    uint8_t bytes[32]={1,1};
    put32(bytes+2,boot); put32(bytes+6,revision); bytes[12]=1;
    put32(bytes+16,changed ? 0xe3f1071eu : 0x8ade7dedu);
    enqueue(2,bytes,21);
    bytes[1]=2; put16(bytes+10,slot); bytes[13]=1; put16(bytes+14,31);
    bytes[20]=(uint8_t)strlen(name); memcpy(bytes+21,name,bytes[20]);
    enqueue(2,bytes,(uint8_t)(21+bytes[20]));
    bytes[1]=3; bytes[10]=bytes[11]=bytes[13]=bytes[14]=bytes[15]=bytes[20]=0;
    enqueue(2,bytes,21);
}
static void tick(uint32_t when) { fake_now=when; poll(NULL); }
static void boot_and_sync(void) {
    app_main();
    tick(1000);
    assert(!link_state.ready && emitted_count==1 && emitted[0].kind==4 && emitted[0].x==1);
    manifest(81,20,false);
    tick(1100);
    assert(link_state.ready && active.revision==20 && g.target.slot==7);
    tick(1120);
    assert(link_state.keys_armed);
}
static unsigned action_count(enum action action) {
    unsigned n=0;
    for (unsigned i=0;i<emitted_count;i++) if (emitted[i].kind==1 && emitted[i].action==action) n++;
    return n;
}
static void start_voice(void) {
    physical_keys=4; tick(1200); tick(1220);
    assert(action_count(VOICE_START)==1);
}
static void assert_original_stop(void) {
    assert(action_count(VOICE_STOP)==1);
    for (unsigned i=0;i<emitted_count;i++) if (emitted[i].action==VOICE_STOP) {
        assert(emitted[i].session==81 && emitted[i].revision==20 && emitted[i].slot==7);
        assert(emitted[i].sequence>1 && emitted[i].ttl<=1000);
    }
}
static void voice_scene_commit(bool busy) {
    boot_and_sync(); start_voice();
    manifest(81,20,false); tick(1250); // Idempotent commit does not cancel a press.
    assert(action_count(VOICE_STOP)==0);
    reject_voice_stop=busy;
    manifest(81,21,true); tick(1300);
    assert(link_state.ready && active.revision==21 && g.target.slot==9);
    if (busy) { assert(action_count(VOICE_STOP)==0); reject_voice_stop=false; tick(1400); }
    assert_original_stop();
    physical_keys=0; tick(1500); tick(1520);
    assert_original_stop(); // The swallowed old key-up cannot send a second STOP.
}
static void rejected_start_has_no_stop(void) {
    boot_and_sync(); reject_voice_start=true;
    physical_keys=4; tick(1200); tick(1220);
    assert(action_count(VOICE_START)==0);
    manifest(81,21,true); tick(1300);
    assert(action_count(VOICE_STOP)==0);
}
static void reconnect_does_not_release_a_new_voice_press(void) {
    boot_and_sync(); start_voice();
    fake_generation=3; tick(1300);
    assert(!link_state.ready && !action_count(VOICE_STOP));
    packet_t hello=emitted[emitted_count-1];
    assert(hello.kind==4 && hello.x==1 && hello.session==81 && hello.uptime==1300);
    manifest(81,20,false); tick(1400);
    physical_keys=0; tick(1500); tick(1520);
    assert(!action_count(VOICE_STOP));
    physical_keys=4; tick(1600); tick(1620); assert(action_count(VOICE_START)==2);
    physical_keys=0; tick(1700); tick(1720);
    assert_original_stop();
}
static void make_conflict(bool same_revision) {
    boot_and_sync();
    fake_generation=3; tick(1200);
    assert(!link_state.ready && active.revision==20);
    manifest(81,same_revision ? 20 : 19,same_revision); tick(1300);
    assert(!link_state.ready && active.revision==20 && active.entries[0].target.slot==7);
    assert(strstr(footer->text,"Back + Voice"));
}
static unsigned hello_count(void) {
    unsigned n=0;
    for (unsigned i=0;i<emitted_count;i++)
        if (emitted[i].kind==4 && emitted[i].action==STATE && emitted[i].x==1) n++;
    return n;
}
static void conflict_stays_quiet_until_resolved(void) {
    make_conflict(false);
    assert(hello_count()==2);
    tick(3200); tick(5200);
    assert(hello_count()==2 && !link_state.ready && active.revision==20);

    // A gateway push can still resolve the conflict without another HELLO.
    manifest(81,20,false); tick(6000); tick(6020);
    assert(link_state.ready && link_state.keys_armed && !scene_conflict);
    assert(hello_count()==2);

    // A new radio generation starts a fresh handshake, even after a conflict.
    fake_generation=5; tick(6100);
    assert(!link_state.ready && !scene_conflict && hello_count()==3);
    manifest(81,20,true); tick(6200);
    assert(!link_state.ready && active.entries[0].target.slot==7);
    tick(8100); assert(hello_count()==3);

    fake_generation=7; tick(8200);
    assert(!link_state.ready && !scene_conflict && hello_count()==4);
    manifest(81,19,false); tick(8300);
    assert(!link_state.ready && scene_conflict);
    physical_keys=5; tick(8400); tick(8420); tick(11420);
    assert(!restarted && strstr(status->text,"Resync requested"));
    assert(strstr(footer->text,"Release all buttons"));
    // An already in-flight conflicting response must not erase the armed hint.
    manifest(81,19,false); tick(11430); tick(14000);
    assert(hello_count()==4 && strstr(status->text,"Resync requested"));
    assert(strstr(footer->text,"Release all buttons") && !restarted);
    physical_keys=0; tick(14020); tick(14040);
    assert(restarted==1 && !action_count(BACK) && !action_count(VOICE_START));
}
static void ready_conflict_disarms_old_targets(bool same_revision, bool busy) {
    boot_and_sync(); start_voice();
    reject_voice_stop=busy;
    manifest(81,same_revision ? 20 : 19,same_revision); tick(1300);
    assert(!link_state.ready && !link_state.keys_armed && scene_conflict);
    assert(active.revision==20 && active.entries[0].target.slot==7);
    assert(!g.touch && !g.side && !pending_selection.slot);
    assert(strstr(footer->text,"Back + Voice"));
    if (busy) {
        assert(!action_count(VOICE_STOP));
        reject_voice_stop=false; tick(1400);
    }
    assert_original_stop();
    assert(strstr(status->text,"Scene revision conflict"));
    physical_keys=0; tick(1500); tick(1520);
    physical_keys=2 | 16; tick(1600); tick(1620); // Power and pointer are blocked.
    assert(!action_count(POWER) && !g.side && action_count(VOICE_START)==1);
    assert_original_stop();

    // A repaired scene still requires all-up before held keys can act again.
    manifest(81,21,true); tick(1800); tick(1820);
    assert(link_state.ready && !link_state.keys_armed && !action_count(POWER));
    physical_keys=0; tick(2000); tick(2020);
    assert(link_state.keys_armed);
    physical_keys=2; tick(2100); tick(2120);
    assert(action_count(POWER)==1);
    packet_t last=emitted[emitted_count-1];
    assert(last.action==POWER && last.revision==21 && last.slot==9);
    assert_original_stop();
}
static void recovery_requires_hold_and_release(bool same_revision) {
    make_conflict(same_revision);
    physical_keys=5; tick(1400); tick(1420);
    tick(4419); assert(!restarted);
    tick(4420); assert(!restarted);
    tick(9000); assert(!restarted); // Never reset while buttons remain pressed.
    physical_keys=1; tick(9020); tick(9040); assert(!restarted);
    physical_keys=0; tick(9060); tick(9080); assert(restarted==1);
    assert(!action_count(BACK) && !action_count(VOICE_START));
}
static void recovery_cancelled_by_new_manifest(void) {
    make_conflict(false);
    physical_keys=5; tick(1400); tick(1420); tick(4420);
    manifest(81,21,true); tick(4430);
    assert(link_state.ready);
    physical_keys=0; tick(4500); tick(4520);
    assert(!restarted && !action_count(BACK) && !action_count(VOICE_START));
}
static void ready_state_never_restarts(void) {
    boot_and_sync(); physical_keys=5; tick(1200); tick(1220); tick(9000);
    physical_keys=0; tick(9020); tick(9040); assert(!restarted);
}
static void recovery_requires_unbroken_hold(void) {
    make_conflict(false);
    physical_keys=5; tick(1400); tick(1420); tick(4419);
    physical_keys=0; tick(4420); tick(4440); assert(!restarted);
    physical_keys=5; tick(4500); tick(4520); tick(7000);
    physical_keys=7; tick(7010); tick(7030); // An extra key cancels the unarmed hold.
    physical_keys=0; tick(9000); tick(9020); assert(!restarted);
}
static void recovery_never_treats_io_failure_as_release(void) {
    make_conflict(false);
    physical_keys=5; tick(1400); tick(1420); tick(4420);
    keys_ok=false; tick(4500); assert(!restarted);
    assert(strstr(footer->text,"Hold Back + Voice"));
    keys_ok=true; physical_keys=0; tick(4520); tick(4540); assert(!restarted);
}
static void recovery_hold_handles_clock_wrap(void) {
    make_conflict(false);
    physical_keys=5; tick(UINT32_MAX-1020); tick(UINT32_MAX-1000);
    tick(1998); assert(!restarted);
    tick(1999); assert(!restarted);
    physical_keys=0; tick(2010); tick(2030); assert(restarted==1);
}
static void fresh_boot_rejects_old_session(void) {
    app_main(); tick(1000);
    manifest(80,99,true); tick(1100);
    assert(!link_state.ready && !active.count);
    manifest(81,1,false); tick(1200);
    assert(link_state.ready && active.revision==1);
}
static void finder_stops_on_link_change(void) {
    boot_and_sync();
    packet_t find={.kind=3,.session=81,.sequence=1,.action=FIND,.x=30,.ttl=600};
    uint8_t bytes[28]; encode(bytes,&find); enqueue(1,bytes,sizeof(bytes)); tick(1200); tick(1300);
    assert(beep_output && find_until);
    fake_generation=2; tick(1320);
    assert(!beep_output && !find_until && !link_state.ready);
}
int main(int argc, char **argv) {
    assert(argc==2);
    if (!strcmp(argv[1],"voice-scene")) voice_scene_commit(false);
    else if (!strcmp(argv[1],"voice-busy")) voice_scene_commit(true);
    else if (!strcmp(argv[1],"voice-rejected")) rejected_start_has_no_stop();
    else if (!strcmp(argv[1],"voice-reconnect")) reconnect_does_not_release_a_new_voice_press();
    else if (!strcmp(argv[1],"rollback")) recovery_requires_hold_and_release(false);
    else if (!strcmp(argv[1],"same-revision")) recovery_requires_hold_and_release(true);
    else if (!strcmp(argv[1],"conflict-quiet")) conflict_stays_quiet_until_resolved();
    else if (!strcmp(argv[1],"ready-rollback")) ready_conflict_disarms_old_targets(false,false);
    else if (!strcmp(argv[1],"ready-same-revision")) ready_conflict_disarms_old_targets(true,false);
    else if (!strcmp(argv[1],"ready-stop-busy")) ready_conflict_disarms_old_targets(true,true);
    else if (!strcmp(argv[1],"recovery-cancel")) recovery_cancelled_by_new_manifest();
    else if (!strcmp(argv[1],"recovery-hold")) recovery_requires_unbroken_hold();
    else if (!strcmp(argv[1],"recovery-io")) recovery_never_treats_io_failure_as_release();
    else if (!strcmp(argv[1],"recovery-wrap")) recovery_hold_handles_clock_wrap();
    else if (!strcmp(argv[1],"ready")) ready_state_never_restarts();
    else if (!strcmp(argv[1],"fresh-boot")) fresh_boot_rejects_old_session();
    else if (!strcmp(argv[1],"find-link")) finder_stops_on_link_change();
    else abort();
    puts(argv[1]);
}

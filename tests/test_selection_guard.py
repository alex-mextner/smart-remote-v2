import asyncio
import copy
import math
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch
from homeassistant.core import callback

import test_runtime as fixtures
from custom_components.smart_remote_v2.runtime import Runtime
from custom_components.smart_remote_v2.core import scene, wire

IEEE, SESSION = fixtures.IEEE, fixtures.SESSION


class SelectionGuardTests(unittest.IsolatedAsyncioTestCase):
    # Reuse the real HA fixture, without inheriting/rerunning its test cases.
    asyncSetUp=fixtures.RuntimeRegressions.asyncSetUp
    asyncTearDown=fixtures.RuntimeRegressions.asyncTearDown
    boot=fixtures.RuntimeRegressions.boot
    until=fixtures.RuntimeRegressions.until
    emit=fixtures.RuntimeRegressions.emit
    frames=fixtures.RuntimeRegressions.frames
    capture=fixtures.RuntimeRegressions.capture

    async def pointing(self):
        config=copy.deepcopy(self.config);config['automatic_pointing']=True
        config['targets']=config['targets'][:2]
        rt=await self.boot(config=config);rt.selected[IEEE]=2
        rt.set_position(IEEE,[3,1,1.2],'world',.01,30)
        rt.calibrations[IEEE]={'q':[1,0,0,0],'session':SESSION,'orientation_epoch':1,
            'frame_id':'world','expires':time.monotonic()+30}
        rt.candidates[IEEE]=(1,time.monotonic()-.3)
        pose={'session':SESSION,'sequence':1,'quaternion':[1,0,0,0],
              'quality':1,'orientation_epoch':1,'uptime_ms':1000}
        return rt,pose

    async def test_calibration_loss_cancels_selection_waiting_for_control_lock(self):
        rt,pose=await self.pointing()
        await rt.control_locks[IEEE].acquire()
        try:
            rt.pose(IEEE,dict(pose));await asyncio.sleep(0)
            rt.pose(IEEE,dict(pose,sequence=2,quality=0,orientation_epoch=2))
        finally:
            rt.control_locks[IEEE].release()
        await self.until(lambda:not rt.background)
        self.assertFalse([p for p in self.frames(3) if p.action==21])

    async def test_actual_radio_lock_checks_guard_again_after_waiting(self):
        rt,pose=await self.pointing();sent=[]
        async def command(*args,**kwargs):sent.append(args)
        cluster=SimpleNamespace(server_commands={1:object()},command=command)
        device=SimpleNamespace(manufacturer='Ultra DIY',model='SmartRemoteV2',
            endpoints={1:SimpleNamespace(in_clusters={0xFC31:cluster})})
        gateway=SimpleNamespace(application_controller=SimpleNamespace(get_device=Mock(return_value=device)))
        rt.send=Runtime.send.__get__(rt,Runtime)
        await rt.radio_locks[IEEE].acquire()
        with patch('homeassistant.components.zha.helpers.get_zha_gateway',return_value=gateway):
            try:
                rt.pose(IEEE,dict(pose))
                await self.until(lambda:bool(getattr(rt,'send_checks',{})))
                rt.pose(IEEE,dict(pose,sequence=2,quality=0,orientation_epoch=2))
            finally:
                rt.radio_locks[IEEE].release()
            await self.until(lambda:not rt.background)
        self.assertEqual(sent,[])

    async def test_finder_expiration_during_persistence_or_radio_wait(self):
        rt = await self.boot()
        sent = []

        async def command(_, payload, **kwargs):
            sent.append(wire.decode(payload))

        cluster = SimpleNamespace(server_commands={1: object()}, command=command)
        device = SimpleNamespace(manufacturer="Ultra DIY", model="SmartRemoteV2",
            endpoints={1: SimpleNamespace(in_clusters={0xFC31: cluster})})
        gateway = SimpleNamespace(application_controller=SimpleNamespace(
            get_device=Mock(return_value=device)))
        rt.send = Runtime.send.__get__(rt, Runtime)
        clock = Mock(wraps=time.monotonic)
        with (
            patch("homeassistant.components.zha.helpers.get_zha_gateway", return_value=gateway),
            patch("custom_components.smart_remote_v2.runtime.time", SimpleNamespace(monotonic=clock)),
        ):
            for lock in (rt.persist_lock, rt.radio_locks[IEEE]):
                with self.subTest(lock=lock):
                    clock.return_value = 100
                    async with lock:
                        finder = asyncio.create_task(rt.find(IEEE, 4))
                        await asyncio.sleep(0)
                        self.assertFalse(finder.done())
                        clock.return_value = 106
                    with self.assertRaisesRegex(ValueError, "expired"):
                        await finder
                    self.assertFalse(sent)

            clock.return_value = 200
            async with rt.radio_locks[IEEE]:
                finder = asyncio.create_task(rt.find(IEEE, 4))
                await self.until(lambda: bool(rt.send_checks))
                clock.return_value = 201
            await finder
            await rt.control(IEEE, 24, ttl_ms=5000)
        self.assertEqual([(p.action, p.ttl_ms) for p in sent], [(22, 4000), (24, 5000)])

    async def test_ha_voice_edges_share_start_identity(self):
        rt = await self.boot()
        received = []
        for action in ("start", "stop"):
            self.hass.bus.async_listen(
                f"smart_remote_v2_voice_{action}", lambda event: received.append(event.data)
            )
        for sequence, action in enumerate((8, 9, 8, 9), start=1):
            self.emit(wire.Packet(
                1, 1, SESSION, sequence, rt.scene.revision, 1, action, 0, 0, 0, 1000, 0
            ))
        await self.until(lambda: len(received) == 4)
        self.assertEqual([event.get("press_id") for event in received], [
            "0011223344556677_11223344_00000001",
            "0011223344556677_11223344_00000001",
            "0011223344556677_11223344_00000003",
            "0011223344556677_11223344_00000003",
        ])

    async def test_matched_voice_release_finishes_after_scene_publication(self):
        import yaml
        from pathlib import Path
        from custom_components.smart_remote_v2.scene_yaml import YamlSceneState
        rt = await self.boot()
        initial = rt.scene.snapshot()
        path = Path(self.temp.name) / "voice-scene.yaml"
        path.write_text(yaml.safe_dump(initial))
        store = YamlSceneState(self.hass, path, initial, self.storage, path.name, {})
        rt.storage = store
        intent = lambda action, **kw: fixtures.RuntimeRegressions.intent(self, rt, action, **kw)
        stopped = []
        self.hass.bus.async_listen("smart_remote_v2_voice_stop", callback(lambda event: stopped.append(event.data)))
        await intent(8)
        press = rt.voice_presses[IEEE]
        started, release = asyncio.Event(), asyncio.Event()
        write = store._write_scene

        async def held_write(candidate):
            started.set()
            await release.wait()
            await write(candidate)

        with patch.object(store, "_write_scene", held_write):
            save = asyncio.create_task(rt.replace_scene(initial, initial["revision"]))
            await started.wait()
            stop = asyncio.create_task(intent(9, revision=initial["revision"]))
            await self.until(lambda: rt.gate.devices[IEEE]["last"] == self.next_seq-1)
            self.assertFalse(stop.done())
            release.set()
            await save
            packet = await stop
        self.assertEqual(self.frames(2)[-1].x, 0)
        await self.until(lambda: len(stopped) >= 1)
        self.assertEqual([event["press_id"] for event in stopped], [press.press_id])
        self.assertNotIn(IEEE, rt.voice_presses)
        self.emit(packet)
        await intent(8)
        current_press = rt.voice_presses[IEEE]
        await intent(9, revision=initial["revision"])
        self.assertEqual(self.frames(2)[-1].x, 1)
        self.assertEqual(rt.voice_presses[IEEE], current_press)
        await intent(7, revision=initial["revision"])
        self.assertEqual(self.frames(2)[-1].x, 1)
        self.assertEqual(len(stopped), 1)
        self.assertFalse(self.calls)

    async def test_expired_voice_release_closes_only_original_press(self):
        rt = await self.boot()
        stopped = []
        self.hass.bus.async_listen("smart_remote_v2_voice_stop", callback(lambda e: stopped.append(e.data)))
        intent = lambda action: fixtures.RuntimeRegressions.intent(self, rt, action)
        for already_expired in (False, True):
            await intent(8)
            press = rt.voice_presses[IEEE]
            sequence = self.next_seq
            self.next_seq += 1
            stop = wire.Packet(1, 1, SESSION, sequence, press.revision, press.slot, 9, 0, 0, 0, 100, 100)
            clock = SimpleNamespace(monotonic=Mock(return_value=100.2 if already_expired else 100.0), time=time.time)
            with patch("custom_components.smart_remote_v2.runtime.time", clock):
                async with rt.persist_lock:
                    rt.queues[IEEE].put_nowait((stop, 100.0))
                    await self.until(lambda: rt.gate.devices[IEEE]["last"] == sequence)
                    clock.monotonic.return_value = 100.2
                await self.until(lambda: any(e["press_id"] == press.press_id for e in stopped))
                self.assertEqual(rt.gate.admit(IEEE, stop, 100, 100.2, matched_voice_release=True), "duplicate_or_old")
                from dataclasses import replace
                for action in (7, 8):
                    self.assertEqual(rt.gate.admit(IEEE, replace(stop, action=action, sequence=sequence+1), 100, 100.2, matched_voice_release=True), "expired")
                self.assertEqual(rt.gate.admit(IEEE, replace(stop, session=SESSION+1), 100, 100.2, matched_voice_release=True), "unknown_session")
                self.assertEqual(rt.gate.admit("unknown", stop, 100, 100.2, matched_voice_release=True), "unpaired")
                self.assertEqual(rt.gate.admit(IEEE, stop, 101, 100, matched_voice_release=True), "expired")
            self.assertEqual(sum(e["press_id"] == press.press_id for e in stopped), 1)
            self.assertNotIn(IEEE, rt.voice_presses)

    async def test_vacuum_info_service_receives_target_identity(self):
        cfg = copy.deepcopy(self.config)
        cfg["vacuum_info_service"] = {"domain": "script", "service": "summary"}
        next(t for t in cfg["targets"] if t["slot"] == 10)["capabilities"] |= 1 << 1
        self.hass.states.async_set("vacuum.demo_robot", "docked")
        rt = await self.boot(config=cfg)
        seen = []
        self.hass.bus.async_listen("smart_remote_v2_vacuum_info", callback(lambda e: seen.append(dict(e.data))))
        from unittest.mock import AsyncMock
        with patch.object(rt, "configured_service", new_callable=AsyncMock) as service:
            await fixtures.RuntimeRegressions.intent(self, rt, 5, slot=10)
            await self.until(lambda: bool(seen))
            self.assertEqual(seen, [{"ieee": IEEE, "entity_id": rt.bindings[10].entity_id}])
            service.assert_awaited_once_with(cfg["vacuum_info_service"], {"object_id": rt.bindings[10].object_id})
            self.assertEqual(self.frames(2)[-1].x, 0)

    async def test_accepted_hello_closes_only_its_original_press(self):
        other = "00:11:22:33:44:55:66:88"
        cfg = copy.deepcopy(self.config)
        cfg["remotes"].append({"ieee":other})
        rt = await self.boot(config=cfg)
        stopped = []
        self.hass.bus.async_listen("smart_remote_v2_voice_stop", callback(lambda event: stopped.append(event.data)))

        def emit_to(ieee, packet):
            self.hass.bus.async_fire("zha_event", {"device_ieee":ieee, "endpoint_id":1,
                "cluster_id":0xfc31, "command":"smart_remote_intent",
                "args":{"payload":wire.encode(packet).hex()}})

        synced = []
        async def sync(ieee):
            synced.append(ieee)
        rt.sync = sync

        async def hello(ieee, session, uptime):
            before = synced.count(ieee)
            emit_to(ieee, wire.Packet(1, 4, session, 0, 0, 0, 24, 0, 1, 0, 5000, uptime))
            await self.until(lambda:synced.count(ieee)>before)

        async def start(ieee, sequence, uptime):
            emit_to(ieee, wire.Packet(1, 1, SESSION, sequence, rt.scene.revision, 1, 8, 0, 0, 0, 1000, uptime))
            await self.until(lambda:ieee in rt.voice_presses)
            return rt.voice_presses[ieee]

        await hello(other, SESSION, 10)
        other_press = await start(other, 1, 20)
        press = await start(IEEE, 1, 0xfffffff2)
        await hello(IEEE, SESSION, 0xffffffef)
        await hello(IEEE, SESSION, press.uptime_ms)
        self.assertEqual(stopped, [])
        await hello(IEEE, SESSION, 4)  # wrap, genuinely later than START
        await hello(IEEE, SESSION, 4)
        await self.until(lambda: len(stopped) >= 1)
        self.assertEqual([event["press_id"] for event in stopped], [press.press_id])
        second = await start(IEEE, 2, 5)
        await hello(IEEE, SESSION, 4)  # delayed duplicate from the first release
        self.assertIn(IEEE, rt.voice_presses)
        await hello(IEEE, SESSION+1, 0)
        await self.until(lambda: len(stopped) >= 2)
        self.assertEqual([event["press_id"] for event in stopped], [press.press_id, second.press_id])
        self.assertTrue(all(event["session"]==SESSION and event["ieee"]==IEEE for event in stopped))
        self.assertEqual(rt.voice_presses[other], other_press)
        self.assertFalse(self.calls)

    async def test_unload_stops_all_recorded_presses_despite_one_service_failure(self):
        other = "00:11:22:33:44:55:66:88"
        cfg = copy.deepcopy(self.config)
        cfg["remotes"].append({"ieee": other})
        cfg["voice_stop_service"] = {"domain": "script", "service": "stop_fixture"}
        rt = await self.boot(config=cfg)
        # Feed the real event ingress on two independent handset sources.
        for source in (IEEE, other):
            for packet in (
                wire.Packet(1,4,SESSION,0,0,0,24,0,1,0,5000,1),
                wire.Packet(1,1,SESSION,1,rt.scene.revision,1,8,0,0,0,1000,10),
            ):
                self.hass.bus.async_fire("zha_event", {"device_ieee":source, "endpoint_id":1,
                    "cluster_id":0xfc31, "command":"smart_remote_intent",
                    "args":{"payload":wire.encode(packet).hex()}})
        await self.until(lambda: len(rt.voice_presses)==2)
        expected = {ieee: press.press_id for ieee, press in rt.voice_presses.items()}
        stopped, services = [], []
        self.hass.bus.async_listen("smart_remote_v2_voice_stop", callback(lambda event: stopped.append(event.data)))
        async def fail_first(spec, extra):
            services.append(extra)
            if len(services)==1:
                raise OSError("synthetic service failure")
        with patch.object(rt, "configured_service", fail_first):
            await rt.close()
        await self.until(lambda:len(stopped)==2)
        self.assertEqual({event["ieee"]:event["press_id"] for event in stopped}, expected)
        self.assertEqual(len(services), 2)
        self.assertEqual(rt.voice_presses, {})
        self.assertNotIn("voice_presses", await self.storage.async_load())
        self.assertFalse(self.calls)

    async def test_new_voice_target_closes_original_before_start_and_rejects_late_release(self):
        other = "00:11:22:33:44:55:66:88"
        cfg = copy.deepcopy(self.config)
        cfg["remotes"].append({"ieee":other})
        rt = await self.boot(config=cfg)
        object_a, object_b = rt.bindings[1].object_id, rt.bindings[2].object_id
        edges = []
        for event in ("start","stop"):
            for target in (object_a, object_b):
                @callback
                def consume(message, event=event, target=target):
                    if message.data["object_id"] == target:
                        edges.append((message.data["ieee"],target,event,message.data["press_id"]))
                self.hass.bus.async_listen("smart_remote_v2_voice_"+event, consume)
        for packet in (
            wire.Packet(1,4,SESSION,0,0,0,24,0,1,0,5000,1),
            wire.Packet(1,1,SESSION,1,rt.scene.revision,1,8,0,0,0,1000,10),
        ):
            self.hass.bus.async_fire("zha_event", {"device_ieee":other, "endpoint_id":1,
                "cluster_id":0xfc31, "command":"smart_remote_intent",
                "args":{"payload":wire.encode(packet).hex()}})
        await self.until(lambda:other in rt.voice_presses)
        other_press = rt.voice_presses[other]
        intent = lambda action, slot, seq: fixtures.RuntimeRegressions.intent(
            self, rt, action, slot=slot, sequence=seq)
        await intent(8,1,10)
        a = rt.voice_presses[IEEE].press_id
        await intent(8,2,12)
        b = rt.voice_presses[IEEE].press_id
        self.emit(wire.Packet(1,1,SESSION,11,rt.scene.revision,1,9,0,0,0,1000,110))
        await intent(9,2,13)
        await self.until(lambda: sum(edge[0]==IEEE for edge in edges) >= 4)
        self.assertEqual([edge[1:] for edge in edges if edge[0]==IEEE],
                         [(object_a,"start",a),(object_a,"stop",a),(object_b,"start",b),(object_b,"stop",b)])
        self.assertEqual(rt.voice_presses[other],other_press)
        await intent(8,1,14)
        rt.config["voice_stop_service"]={"domain":"script","service":"synthetic"}
        with patch.object(rt, "configured_service", side_effect=OSError("fixture stop failure")):
            await intent(8,2,15)
        self.assertNotIn(IEEE,rt.voice_presses)
        self.assertEqual(self.frames(2)[-1].x,2)
        await self.until(lambda: sum(edge[0]==IEEE for edge in edges) >= 6)
        self.assertEqual([edge[1:3] for edge in edges if edge[0]==IEEE][-2:],
                         [(object_a,"start"),(object_a,"stop")])
        self.assertEqual(rt.voice_presses[other],other_press)
        rt.config.pop("voice_stop_service")
        self.assertFalse(self.calls)

    async def test_failed_voice_service_on_hello_still_syncs_accepted_session(self):
        from unittest.mock import AsyncMock
        rt = await self.boot()
        await fixtures.RuntimeRegressions.intent(self,rt,8)
        press = rt.voice_presses[IEEE]
        stopped = []
        self.hass.bus.async_listen("smart_remote_v2_voice_stop",callback(lambda event:stopped.append(event.data)))
        rt.config["voice_stop_service"] = {"domain":"script","service":"fixture"}
        sync = AsyncMock()
        with patch.object(rt, "sync", sync), patch.object(rt, "configured_service", side_effect=OSError("test")):
            self.emit(wire.Packet(1,4,SESSION+1,0,0,0,24,0,1,0,5000,0))
            await self.until(lambda:sync.await_count==1,timeout=.5)
        sync.assert_awaited_once_with(IEEE)
        self.assertEqual([event["press_id"] for event in stopped],[press.press_id])
        self.assertNotIn(IEEE,rt.voice_presses)
        self.assertEqual(rt.gate.devices[IEEE]["session"],SESSION+1)
        self.assertFalse(self.calls)

    async def test_automatic_selection_carries_epoch_and_source_uptime(self):
        rt,pose=await self.pointing()
        rt.pose(IEEE,dict(pose))
        await self.until(lambda:any(p.action==21 for p in self.frames(3)))
        packet=next(p for p in self.frames(3) if p.action==21)
        self.assertEqual(packet.x&0xffff|(packet.y&0xffff)<<16,1)
        self.assertEqual(packet.uptime_ms,1000)
        self.assertGreaterEqual(packet.ttl_ms,99)
        self.assertLessEqual(packet.ttl_ms,100)

    async def test_replaced_position_cancels_queued_old_choice(self):
        rt,pose=await self.pointing()
        await rt.control_locks[IEEE].acquire()
        try:
            rt.pose(IEEE,dict(pose));await asyncio.sleep(0)
            rt.set_position(IEEE,[8,1,1.2],'world',.01,30)
        finally:
            rt.control_locks[IEEE].release()
        await self.until(lambda:not rt.background)
        self.assertFalse([p for p in self.frames(3) if p.action==21])

    async def test_wire_ttl_does_not_outlive_short_position_evidence(self):
        rt,pose=await self.pointing()
        rt.set_position(IEEE,[3,1,1.2],'world',.01,.04)
        rt.pose(IEEE,dict(pose))
        await self.until(lambda:any(p.action==21 for p in self.frames(3)))
        packet=next(p for p in self.frames(3) if p.action==21)
        self.assertGreater(packet.ttl_ms,0)
        self.assertLessEqual(packet.ttl_ms,40)

    async def test_heading_calibration_preserves_gravity_vertical(self):
        rt,pose=await self.pointing()
        # The fixture's TV is on +Y; rotate the measured handset heading to +X.
        half=-math.pi/4
        pose['quaternion']=[math.cos(half),0,0,math.sin(half)]
        rt.pose(IEEE,pose)
        rt.calibrate(IEEE,1)
        correction=rt.calibrations[IEEE]['q']
        self.assertEqual(scene.mv(scene.rotation(correction),(0,0,1)),(0.,0.,1.))
        forward=scene.forward_vector(pose['quaternion'],1,correction)
        self.assertAlmostEqual(forward[0],0.,places=8)
        self.assertAlmostEqual(forward[1],1.,places=8)

    async def test_heading_calibration_rejects_pitch_disagreement_and_tilted_frame(self):
        rt,pose=await self.pointing()
        pose['quaternion']=[math.cos(.2),math.sin(.2),0,0]
        rt.pose(IEEE,pose)
        with self.assertRaisesRegex(ValueError,'pitch'):
            rt.calibrate(IEEE,1)
        raw=rt.scene.snapshot()
        frame=copy.deepcopy(raw['frames'][0])
        frame.update(id='tilted',parent_id=raw['root_frame_id'],
                     quaternion_wxyz=[math.cos(.2),math.sin(.2),0,0])
        raw['frames'].append(frame);rt.scene=scene.SceneStore(raw)
        rt.set_position(IEEE,[3,1,1.2],'tilted',.01,30)
        with self.assertRaisesRegex(ValueError,'Z-up'):
            rt.calibrate(IEEE,1)

    async def test_calibration_retains_geometry_error_and_rejects_bad_target_survey(self):
        rt,pose=await self.pointing()
        rt.set_position(IEEE,[3,1,1.2],'world',.1,30)
        rt.pose(IEEE,pose);rt.calibrate(IEEE,1)
        error=rt.calibrations[IEEE]['accuracy_deg']
        self.assertGreater(error,0.)
        rt.set_position(IEEE,[3,1,1.2],'world',.001,30)
        self.assertEqual(rt.calibrations[IEEE]['accuracy_deg'],error)
        raw=rt.scene.snapshot()
        target_id=rt.bindings[1].object_id
        next(o for o in raw['objects'] if o['id']==target_id)['metric']['accuracy_m']=1.
        rt.scene=scene.SceneStore(raw)
        with self.assertRaisesRegex(ValueError,'geometry is too uncertain'):
            rt.calibrate(IEEE,1)


if __name__=='__main__':unittest.main()

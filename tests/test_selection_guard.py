import asyncio
import copy
import math
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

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

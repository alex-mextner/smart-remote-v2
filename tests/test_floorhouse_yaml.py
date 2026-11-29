"""Private YAML authority, with the real HA config-entry lifecycle."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import yaml

import test_runtime as fixtures
from custom_components.smart_remote_v2 import async_setup_entry, async_unload_entry
from custom_components.smart_remote_v2.const import DOMAIN
from custom_components.smart_remote_v2.core.scene import RevisionConflict
from custom_components.smart_remote_v2.scene_yaml import YamlSceneState, read_scene


class FloorhouseYamlTests(IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.RuntimeRegressions.asyncSetUp
    asyncTearDown = fixtures.RuntimeRegressions.asyncTearDown

    def configure_yaml(self):
        root = Path(self.hass.config.config_dir)
        self.path = root / "floorhouse.yaml"
        self.path.write_text(yaml.safe_dump(self.seed))
        (root / "provider.json").write_text(json.dumps(
            {"scene_only": True, "scene_yaml_file": self.path.name}))
        self.entry = SimpleNamespace(data={"bindings_file": "provider.json"})

    async def test_cas_yaml_is_only_authority_and_retains_extensions(self):
        self.configure_yaml()
        await async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN]
        candidate = runtime.scene.snapshot()
        candidate['schematic']['plant:fern']['x'] += 5
        candidate['operator_extension'] = {'group': 'synthetic'}
        saved = await runtime.replace_scene(candidate, candidate['revision'])
        self.assertEqual(read_scene(self.path), saved)
        marker = json.loads(Path(self.hass.config.path('.storage', DOMAIN + '_durable.json')).read_text())
        self.assertNotIn('scene', marker['data'])
        inode = self.path.stat().st_ino
        await async_unload_entry(self.hass, self.entry)
        self.assertEqual(self.path.stat().st_ino, inode)
        await async_setup_entry(self.hass, self.entry)
        self.assertEqual(self.hass.data[DOMAIN].scene.snapshot(), saved)
        self.assertEqual(self.radio, [])
        self.assertEqual(self.calls, [])

    async def test_inventory_add_measure_and_protect_active_remote_target(self):
        from custom_components.smart_remote_v2.runtime import Runtime
        runtime = Runtime(self.hass, self.config, self.seed, self.storage)
        self.runtimes.append(runtime)
        await runtime.start()
        next_scene = runtime.scene.snapshot()
        item = {"id": "plant:added", "label": "New plant", "kind": "plant", "capabilities": []}
        next_scene["objects"].append(item)
        saved = await runtime.replace_scene(next_scene, next_scene["revision"])
        self.assertIn(item, saved["objects"])
        nearby = lambda: [row["id"] for row in runtime.scene.nearby([0, 0], 10, "world", "plant")]
        self.assertNotIn(item["id"], nearby())
        provenance = next(obj["metric"]["provenance"] for obj in next_scene["objects"] if obj.get("metric"))
        item["metric"] = {"frame_id":"world", "position_m":[1, 1], "accuracy_m":0.1, "provenance":provenance}
        next_scene["revision"] = saved["revision"]
        saved = await runtime.replace_scene(next_scene, saved["revision"])
        self.assertIn(item["id"], nearby())
        candidate = copy.deepcopy(saved)
        bound = next(iter(runtime.bindings.values())).object_id
        candidate["objects"] = [row for row in candidate["objects"] if row["id"] != bound]
        candidate.get("schematic", {}).pop(bound, None)
        with self.assertRaisesRegex(ValueError, "configured target"):
            await runtime.replace_scene(candidate, saved["revision"])
        self.assertEqual(runtime.scene.snapshot(), saved)
        self.assertFalse(self.calls)

    async def test_size_rejection_keeps_yaml_checkpoint_and_accepts_next_valid_edit(self):
        from custom_components.smart_remote_v2.scene_yaml import LIMIT, SceneYamlTooLarge
        self.configure_yaml()
        await async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN]
        before = runtime.scene.snapshot()
        yaml_bytes = self.path.read_bytes()
        durable = Path(self.hass.config.path('.storage', DOMAIN + '_durable.json'))
        checkpoint_bytes = durable.read_bytes()
        candidate = dict(before, private_extension="x\n" * 215000)
        # Accepted by the websocket JSON byte cap but block-style YAML exceeds it.
        self.assertLess(len(json.dumps(candidate).encode()), LIMIT)
        with self.assertRaises(SceneYamlTooLarge):
            await runtime.replace_scene(candidate, before["revision"])
        self.assertEqual(self.path.read_bytes(), yaml_bytes)
        self.assertEqual(durable.read_bytes(), checkpoint_bytes)
        self.assertFalse(runtime.storage.effects_blocked)
        self.assertEqual(runtime.scene.snapshot(), before)
        saved = await runtime.replace_scene(before, before["revision"])
        self.assertEqual(saved["revision"], before["revision"] + 1)

    async def test_busy_external_lock_prevents_write_and_remains_retryable(self):
        import asyncio
        import fcntl
        import threading
        from custom_components.smart_remote_v2.scene_yaml import SceneYamlBusy
        self.configure_yaml()
        await async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN]
        before = runtime.scene.snapshot()
        yaml_bytes = self.path.read_bytes()
        with open(str(self.path)+".lock", "a") as external:
            fcntl.flock(external, fcntl.LOCK_EX)
            with self.assertRaises(SceneYamlBusy):
                await asyncio.wait_for(runtime.replace_scene(before, before["revision"]), 1)
            # Cancel while the real executor is about to encounter the held lock.
            loop = asyncio.get_running_loop()
            entered, proceed = asyncio.Event(), threading.Event()
            original = runtime.storage._save
            def delayed(value):
                loop.call_soon_threadsafe(entered.set)
                if not proceed.wait(2):
                    raise AssertionError("test worker not released")
                original(value)
            with patch.object(runtime.storage, "_save", delayed):
                task = asyncio.create_task(runtime.replace_scene(before, before["revision"]))
                await entered.wait()
                task.cancel()
                proceed.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 1)
            self.assertFalse(runtime.storage.effects_blocked)
            self.assertEqual(self.path.read_bytes(), yaml_bytes)
            self.assertEqual(runtime.scene.snapshot(), before)
        saved = await runtime.replace_scene(before, before["revision"])
        self.assertEqual(saved["revision"], before["revision"]+1)

    async def test_cancelled_publication_drains_and_retains_executor_failure_as_cause(self):
        import asyncio
        import threading
        self.configure_yaml()
        for error in (OSError("synthetic disk error"), RevisionConflict("synthetic drift")):
            with self.subTest(error=type(error).__name__):
                await async_setup_entry(self.hass, self.entry)
                runtime = self.hass.data[DOMAIN]
                before = runtime.scene.snapshot()
                loop = asyncio.get_running_loop()
                entered, release = asyncio.Event(), threading.Event()
                def fail_after_cancel(candidate):
                    loop.call_soon_threadsafe(entered.set)
                    if not release.wait(2):
                        raise AssertionError("executor was not released")
                    raise error
                with patch.object(runtime.storage, "_save", fail_after_cancel):
                    publish = asyncio.create_task(runtime.replace_scene(before, before["revision"]))
                    await entered.wait()
                    publish.cancel()
                    await asyncio.sleep(0)
                    self.assertFalse(publish.done())
                    release.set()
                    with self.assertRaises(asyncio.CancelledError) as raised:
                        await publish
                self.assertIs(raised.exception.__cause__, error)
                self.assertTrue(runtime.storage.faulted)
                self.assertEqual(runtime.scene.snapshot(), before)
                self.assertTrue(await async_unload_entry(self.hass, self.entry))

    async def test_unload_while_sequence_write_drains_keeps_checkpoint(self):
        import asyncio
        import threading
        self.configure_yaml()
        cfg = dict(self.config, scene_yaml_file=self.path.name)
        cfg.pop("scene_file")
        Path(self.hass.config.path("provider.json")).write_text(json.dumps(cfg))
        await async_setup_entry(self.hass, self.entry)
        rt = self.hass.data[DOMAIN]
        original = rt.storage.durable._write
        loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), threading.Event()
        def delayed(payload):
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(2):
                raise AssertionError("test worker not released")
            original(payload)
        rt.send = lambda *args: asyncio.sleep(0)
        with patch.object(rt.storage.durable, "_write", delayed):
            fixtures.RuntimeRegressions.emit(self,fixtures.wire.Packet(
                1,4,fixtures.SESSION,0,0,0,24,0,1,0,5000,1))
            await entered.wait()
            unload = asyncio.create_task(async_unload_entry(self.hass, self.entry))
            await asyncio.sleep(0)
            self.assertFalse(unload.done())
            release.set()
            self.assertTrue(await unload)
        self.assertTrue(rt.storage.faulted)
        self.assertNotIn(DOMAIN, self.hass.data)
        saved = await rt.storage.durable.async_load()
        self.assertEqual(saved["sessions"][fixtures.IEEE]["session"],fixtures.SESSION)
        self.assertEqual(saved["scene_checkpoint"],rt.storage.anchor)
        self.assertFalse(self.calls)

    async def test_external_drift_and_failed_write_preserve_published_scene(self):
        self.configure_yaml()
        await async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN]
        before = runtime.scene.snapshot()
        candidate = copy.deepcopy(before)
        candidate['schematic']['plant:fern']['x'] += 2
        with patch('os.replace', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                await runtime.replace_scene(candidate, before['revision'])
        self.assertEqual(runtime.scene.snapshot(), before)
        self.assertEqual(read_scene(self.path), before)
        # A reload is needed after an uncertain filesystem write.
        self.assertTrue(await async_unload_entry(self.hass, self.entry))
        await async_setup_entry(self.hass, self.entry)
        runtime = self.hass.data[DOMAIN]
        self.path.write_text(yaml.safe_dump(candidate))
        with self.assertRaises(RevisionConflict):
            await runtime.replace_scene(candidate, before['revision'])
        self.assertEqual(runtime.scene.snapshot(), before)

    async def test_unstarted_provider_is_never_exposed(self):
        self.configure_yaml()
        with patch.object(YamlSceneState, 'async_save', side_effect=OSError('bad disk')):
            with self.assertRaisesRegex(OSError, 'bad disk'):
                await async_setup_entry(self.hass, self.entry)
        self.assertNotIn(DOMAIN, self.hass.data)

    async def test_duplicate_keys_and_aliases_are_rejected(self):
        self.configure_yaml()
        for invalid in ['revision: 1\nrevision: 2', 'a: &a 4\nb: *a']:
            self.path.write_text(invalid)
            with self.assertRaises(ValueError):
                read_scene(self.path)

    async def test_gateway_migrates_and_recovers_session_watermarks_after_second_write_failure(self):
        self.configure_yaml()
        from custom_components.smart_remote_v2.durable import DurableState
        from custom_components.smart_remote_v2.runtime import Runtime

        cfg = dict(self.config, scene_yaml_file=self.path.name)
        cfg.pop('scene_file', None)
        Path(self.hass.config.path('provider.json')).write_text(json.dumps(cfg))
        durable = DurableState(self.hass, self.hass.config.path('.storage', DOMAIN + '_durable.json'))
        base = Runtime(self.hass, cfg, self.seed, self.storage)
        legacy = base.snapshot()
        legacy['sessions'] = {fixtures.IEEE: {'session': 99, 'last': 40, 'retired': [34]}}
        legacy['host_sequences'] = {fixtures.IEEE: {'session': 99, 'reserved': 64}}
        await durable.async_save(legacy)
        # Keep the real runtime and avoid contacting a coordinator at startup.
        with patch.object(Runtime, '_initial_sync'):
            await async_setup_entry(self.hass, self.entry)
            rt = self.hass.data[DOMAIN]
            before = rt.scene.snapshot()
            self.assertEqual(rt.gate.export(), legacy['sessions'])
            self.assertEqual(rt.host_reserved[fixtures.IEEE], 64)
            self.assertNotIn('scene', await durable.async_load())
            with patch.object(rt.storage.durable, 'async_save', side_effect=OSError('runtime disk')):
                with self.assertRaisesRegex(OSError, 'runtime disk'):
                    await rt.replace_scene(before, before['revision'])
            with self.assertRaises(OSError):
                rt.guard_storage()
            self.assertEqual(rt.scene.snapshot(), before)
            self.assertEqual(read_scene(self.path)['revision'], before['revision'] + 1)
            await async_unload_entry(self.hass, self.entry)
            await async_setup_entry(self.hass, self.entry)
            recovered = self.hass.data[DOMAIN]
            self.assertEqual(recovered.scene.snapshot(), read_scene(self.path))
            self.assertEqual(recovered.gate.export(), legacy['sessions'])
            self.assertEqual(recovered.host_reserved[fixtures.IEEE], 64)
            await async_unload_entry(self.hass, self.entry)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.radio, [])

    async def test_failed_legacy_migration_leaves_old_authority_intact(self):
        self.configure_yaml()
        from custom_components.smart_remote_v2.durable import DurableState
        durable = DurableState(self.hass, self.hass.config.path('.storage', DOMAIN + '_durable.json'))
        legacy = {'scene': self.seed, 'sessions': {}, 'host_sequences': {}}
        await durable.async_save(legacy)
        with patch.object(DurableState, 'async_save', side_effect=OSError('legacy disk')):
            with self.assertRaisesRegex(OSError, 'legacy disk'):
                await async_setup_entry(self.hass, self.entry)
        self.assertNotIn(DOMAIN, self.hass.data)
        self.assertEqual(await durable.async_load(), legacy)
        self.assertEqual(read_scene(self.path), self.seed)

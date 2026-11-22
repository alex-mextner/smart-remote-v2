"""Universal scene provider can run without a handset or configured coordinator."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from homeassistant.config_entries import ConfigEntries

import test_runtime as fixtures
from custom_components.smart_remote_v2 import async_setup_entry, async_unload_entry
from custom_components.smart_remote_v2.const import DOMAIN
from custom_components.smart_remote_v2.runtime import Runtime
from custom_components.smart_remote_v2.config_flow import ConfigFlow
from custom_components.smart_remote_v2.core.scene import RevisionConflict
from custom_components.smart_remote_v2 import websocket


class SceneOnlyTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.RuntimeRegressions.asyncSetUp
    asyncTearDown=fixtures.RuntimeRegressions.asyncTearDown

    async def test_entry_persists_publishes_and_reloads_scene_without_radio(self):
        root=Path(self.hass.config.config_dir)
        (root/'scene.json').write_text(json.dumps(self.seed))
        (root/'scene-only.json').write_text(json.dumps({'scene_only':True,'scene_file':'scene.json'}))
        entry=SimpleNamespace(data={'bindings_file':'scene-only.json'})
        self.assertTrue(await async_setup_entry(self.hass,entry))
        runtime=self.hass.data[DOMAIN]
        self.assertEqual(runtime.remotes,{})
        self.assertEqual(runtime.bindings,{})
        self.assertEqual(runtime.tasks,[])
        self.assertEqual(runtime.unsubs,[])
        connection=SimpleNamespace(user=SimpleNamespace(is_admin=True),send_result=Mock(),
            send_event=Mock(),send_error=Mock(),subscriptions={})
        websocket.get_scene(self.hass,connection,{'id':1,'projection':False})
        self.assertEqual(connection.send_result.call_args.args[1]['scene_id'],self.seed['scene_id'])
        websocket.subscribe(self.hass,connection,{'id':2})
        candidate=copy.deepcopy(runtime.scene.snapshot())
        candidate['schematic']['plant:fern']['x']+=20
        result=await runtime.replace_scene(candidate,runtime.scene.revision)
        await self.hass.async_block_till_done()
        connection.send_event.assert_called_once_with(2,{'scene_id':result['scene_id'],'revision':result['revision']})
        with self.assertRaises(RevisionConflict):
            await runtime.replace_scene(candidate,candidate['revision'])
        websocket.nearby(self.hass,connection,{'id':3,'origin':[2,1],'radius_m':5.,'frame_id':'world','kind':'plant'})
        self.assertGreaterEqual(len(connection.send_result.call_args.args[1]),2)
        connection.subscriptions[2]()
        self.assertTrue(await async_unload_entry(self.hass,entry))
        self.assertTrue(await async_setup_entry(self.hass,entry))
        restored=self.hass.data[DOMAIN]
        self.assertEqual(restored.scene.snapshot(),result)
        self.assertTrue(await async_unload_entry(self.hass,entry))
        self.assertEqual(self.calls,[])
        self.assertEqual(self.radio,[])

    async def test_scene_only_cannot_hide_configured_remotes_or_relax_normal_mode(self):
        with self.assertRaisesRegex(ValueError,'empty remotes'):
            Runtime(self.hass,dict(self.config,scene_only=True),self.seed,self.storage)
        with self.assertRaisesRegex(ValueError,'configure1..32'):
            Runtime(self.hass,{'remotes':[],'targets':[]},self.seed,self.storage)
        manifest=json.loads((fixtures.ROOT/'integration/custom_components/smart_remote_v2/manifest.json').read_text())
        self.assertNotIn('zha',manifest.get('dependencies',[]))
        self.assertIn('zha',manifest['after_dependencies'])
        self.assertIn('websocket_api',manifest['dependencies'])

    async def test_config_flow_accepts_scene_only_and_rejects_mixed_mode(self):
        self.hass.config_entries = ConfigEntries(self.hass, {})
        path=Path(self.hass.config.path('scene-only.json'))
        path.write_text(json.dumps({'scene_only':True,'scene_file':'spatial_scene.json'}))
        flow=ConfigFlow();flow.hass=self.hass
        result=await flow.async_step_user({'bindings_file':path.name})
        self.assertEqual(result['type'],'create_entry')
        self.assertEqual(result['title'],'Spatial scene')
        path.write_text(json.dumps(dict(self.config,scene_only=True)))
        flow=ConfigFlow();flow.hass=self.hass
        result=await flow.async_step_user({'bindings_file':path.name})
        self.assertEqual(result['errors'],{'base':'invalid_config'})


if __name__=='__main__':unittest.main()

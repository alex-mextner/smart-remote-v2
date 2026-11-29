import copy
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
import yaml
import unittest
from tools.floorhouse_migration import main, prepare


class MigrationTests(unittest.TestCase):
    def test_overlay_only_unknown_data_and_existing_card_identity_preserved(self):
        original = {'views':[{'cards':[{'type':'custom:floorhouse-card','id':'A','future':[1],
          'floors':[{'id':'f','rooms':[{'id':'r','custom':{'a':7}}],'objects':[
          {'type':'plant','x':2,'y':3,'w':1,'h':1,'future':'keep'}]}]}]}]}
        before=copy.deepcopy(original)
        after,scene=prepare(original,'scene:test')
        card=after['views'][0]['cards'][0]
        self.assertEqual(card.pop('scene_id'),'scene:test')
        oid=card['floors'][0]['objects'][0].pop('scene_object_id')
        self.assertEqual(after,before)
        self.assertEqual(original,before)
        self.assertEqual(scene['objects'][0]['id'],oid)
        self.assertNotIn('metric',scene['objects'][0])
        self.assertEqual(scene['schematic'][oid],{'x':2,'y':3,'width':1,'height':1,'source_space':{'card_id':'A','floor_id':'f'}})

    def test_existing_binding_and_multiple_cards_are_not_overwritten(self):
        with self.assertRaisesRegex(ValueError,'Already bound'):
            prepare({'type':'custom:floorhouse-card','scene_id':'other'})
        with self.assertRaisesRegex(ValueError,'exactly one'):
            prepare([{'type':'custom:floorhouse-card'}]*2)


    def test_cli_emits_loadable_private_yaml_before_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.json", Path(tmp) / "result"
            label = "Тест\x85\x88"
            card = {"type": "custom:floorhouse-card", "id": "C", "floors": [{"id": "F",
                    "objects": [{"type": "light", "title": label, "x": 5e-5, "y": 2}]}]}
            source.write_text(json.dumps(card), encoding="utf-8")
            with patch("sys.argv", ["migrate", str(source), str(output)]):
                main(lambda _: None)
                loaded = yaml.safe_load((output / "room-scene.yaml").read_bytes())
                self.assertEqual(loaded["objects"][0]["label"], label + " (1)")
                self.assertEqual(next(iter(loaded["schematic"].values()))["x"], 5e-5)
                self.assertEqual(output.stat().st_mode & 0o777, 0o700)
                self.assertTrue(all(f.stat().st_mode & 0o777 == 0o600 for f in output.iterdir()))
                with self.assertRaises(FileExistsError):
                    main(lambda _: None)
                for f in output.iterdir():
                    f.unlink()
                output.rmdir()
                card["future"] = float("nan")
                source.write_text(json.dumps(card), encoding="utf-8")
                with self.assertRaises(ValueError):
                    main(lambda _: None)
                self.assertFalse(output.exists())

    def test_same_xy_on_two_floors_retains_source_through_projection_replace(self):
        from custom_components.smart_remote_v2.core.scene import SceneStore
        obj = {"type": "light", "x": 1, "y": 2}
        card = {"type": "custom:floorhouse-card", "id": "C", "floors": [
            {"id": floor, "objects": [dict(obj)]} for floor in ("F1", "F2")]}
        _, scene = prepare(card, "scene:test")
        store = SceneStore(scene)
        compact = store.projection()
        self.assertTrue(all("source_space" not in layout for layout in compact["schematic"].values()))
        snapshot = store.replace(compact, store.revision)
        self.assertEqual([layout["source_space"] for layout in snapshot["schematic"].values()],
                         [{"card_id": "C", "floor_id": floor} for floor in ("F1", "F2")])

    def test_output_failure_cleans_only_owned_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.json", Path(tmp) / "result"
            source.write_bytes(b'{"type":"custom:floorhouse-card","floors":[]}')
            original = source.read_bytes()
            real_open = os.open

            def fail_second(path, flags, mode):
                if Path(path).name == "dashboard-after.json":
                    self.assertTrue((output / "dashboard-before.json").is_file())
                    raise OSError("injected write failure")
                return real_open(path, flags, mode)

            with patch("sys.argv", ["migrate", str(source), str(output)]), \
                 patch("tools.floorhouse_migration.os.open", side_effect=fail_second):
                with self.assertRaisesRegex(OSError, "injected"):
                    main(lambda _: None)
            self.assertFalse(output.exists())
            self.assertEqual(source.read_bytes(), original)

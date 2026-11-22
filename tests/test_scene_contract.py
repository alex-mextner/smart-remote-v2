"""Compatibility with the actual public spatial-fusion scene parser.

CI installs a pinned public spatial-fusion commit. A standalone gateway checkout
may run its other tests without this optional reference-library dependency.
"""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integration/custom_components/smart_remote_v2"))
from core.scene import SceneStore

try:
    from spatial_fusion.scene import Scene
except ModuleNotFoundError as error:
    if error.name != "spatial_fusion":
        raise
    Scene = None


@unittest.skipIf(
    Scene is None, "optional pinned spatial-fusion dependency is not installed"
)
class SceneContract(unittest.TestCase):
    def seed(self):
        return json.loads((ROOT / "examples/scene.json").read_text())

    def test_example_projection_roundtrips_through_public_scene(self):
        public = Scene.from_dict(SceneStore(self.seed()).projection())
        self.assertEqual(Scene.from_json(public.to_json()).to_dict(), public.to_dict())

    def test_nested_editor_extensions_are_private_and_preserved(self):
        raw = self.seed()
        raw["frames"][0]["provenance"]["editor_note"] = {"private": True}
        fern = next(o for o in raw["objects"] if o["id"] == "plant:fern")
        fern["metric"]["provenance"]["editor_note"] = {"private": True}
        fern["metric"]["aim_points"][0]["handle_color"] = "red"
        raw["schematic"]["light:demo"]["editor_note"] = {"private": True}
        store = SceneStore(raw)
        projection = store.projection()
        public = Scene.from_dict(projection)
        self.assertEqual(Scene.from_json(public.to_json()).to_dict(), public.to_dict())
        self.assertEqual(store.snapshot(), raw)
        self.assertNotIn("editor_note", projection["frames"][0]["provenance"])
        self.assertNotIn("editor_note", projection["schematic"]["light:demo"])
        updated = store.replace(store.projection(), store.revision)
        expected = dict(raw, revision=raw["revision"] + 1)
        self.assertEqual(updated, expected)
        self.assertEqual(store.snapshot(), expected)


if __name__ == "__main__":
    unittest.main()

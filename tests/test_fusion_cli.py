import json
from pathlib import Path
import subprocess
import sys
import unittest

from tools.fusion_bridge.__main__ import decode_line, load_config

ROOT=Path(__file__).resolve().parents[1]


class FusionCLITests(unittest.TestCase):
    def test_synthetic_replay_is_complete_and_does_not_use_network(self):
        result=subprocess.run([sys.executable,'-m','tools.fusion_bridge','--config',
            'examples/fusion.synthetic.json','--replay','examples/fusion.synthetic.jsonl'],
            cwd=ROOT,capture_output=True,text=True,check=True)
        report=json.loads(result.stdout)
        self.assertEqual(report['mode'],'replay')
        self.assertEqual(report['accepted'],32)
        self.assertEqual(report['rejected'],0)
        self.assertEqual(report['state']['position_m'],[1.,2.,.8])
        self.assertTrue(report['synthetic'])

    def test_example_cannot_be_switched_into_live_by_command_line(self):
        with self.assertRaisesRegex(ValueError,'physical'):
            load_config(ROOT/'examples/fusion.synthetic.json',live=True)

    def test_duplicate_json_fields_and_nonfinite_input_are_rejected(self):
        with self.assertRaises(ValueError): decode_line(b'{"type":"imu","type":"position"}',{})
        with self.assertRaises(ValueError): decode_line(b'{"timestamp":NaN}',{})
        self.assertIsNone(decode_line(b'@mag {"schema":1,"type":"magnetic_field"}',{}))
        self.assertIsNone(decode_line(b'I (123) board: initialized',{}))


if __name__=='__main__': unittest.main()

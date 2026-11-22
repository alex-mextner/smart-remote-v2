import json
from pathlib import Path
import unittest

from normalize import normalize


class RangeTests(unittest.TestCase):
    def setUp(self):
        here = Path(__file__).resolve().parent
        self.config = json.loads((here / "survey.synthetic.json").read_text())
        self.rows = (here / "reports.synthetic.jsonl").read_text().splitlines()

    def test_fixture(self):
        (event,) = normalize(self.rows, self.config)
        self.assertEqual(event.timestamp, 1.625)
        self.assertEqual(event.data["range_m"], 4.0)
        self.assertEqual(event.clock_id, "synthetic-c6:boot:42")
        self.assertTrue(event.synthetic)

    def test_unknown_anchor_and_duplicate(self):
        with self.assertRaises(ValueError):
            list(normalize(self.rows + [self.rows[-1]], self.config))
        self.config["responders"].clear()
        with self.assertRaises(ValueError):
            list(normalize(self.rows, self.config))

    def test_reboot_uses_new_clock(self):
        row = json.loads(self.rows[-1])
        row["boot"] += 1
        first, second = normalize(self.rows + [json.dumps(row)], self.config)
        self.assertNotEqual(first.clock_id, second.clock_id)

    def test_calibration_required(self):
        anchor = next(iter(self.config["responders"].values()))
        anchor["range_variance_m2"] = -1
        with self.assertRaises(ValueError):
            list(normalize(self.rows, self.config))
        del anchor["position_covariance_m2"]
        with self.assertRaises(KeyError):
            list(normalize(self.rows, self.config))


if __name__ == "__main__":
    unittest.main()

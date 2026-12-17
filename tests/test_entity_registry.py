import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "daikin_altherma_modbus"))
from entity_registry import desired_id, repair_once, old_safe, suffix_match

CFG = {"entity_prefix": "daikin_altherma_4", "node_id": "daikin_altherma_4",
       "enable_writes": False, "oude_daikin_entiteiten_archiveren": True}
ITEM = {"id": "sensor_three_way_valve", "type": "sensor", "key": "three_way_valve",
        "object": "3_wegklep_functie"}
TARGET = desired_id(ITEM, CFG)
SOURCE = TARGET + "_2"


class FakeRegistry:
    def __init__(self, active=False, platform="daikin_altherma_modbus"):
        self.rows = {TARGET: {"platform": platform, "unique_id": "legacy", "config_entry_id": "old"},
                     SOURCE: {"platform": "mqtt", "unique_id": CFG["node_id"] + "_" + ITEM["id"]}}
        self.states = {SOURCE: "Verwarmen"}
        if active:
            self.states[TARGET] = "Verwarmen"

    def snapshot(self):
        return dict(self.rows), dict(self.states)

    def disabled_configs(self):
        return {"old"}

    def details(self, ids):
        return {key: self.rows.get(key) for key in ids}

    def rename(self, old, new):
        assert new not in self.rows
        self.rows[new] = self.rows.pop(old)
        if old in self.states:
            self.states[new] = self.states.pop(old)


class RepairTests(unittest.TestCase):
    def run_repair(self, api):
        with tempfile.TemporaryDirectory() as tmp:
            return repair_once(api, CFG, [ITEM], Path(tmp) / "journal.jsonl", threading.Event())

    def test_archives_disabled_and_renames(self):
        api = FakeRegistry()
        self.assertEqual(self.run_repair(api), (0, 1, 0))
        self.assertEqual(api.rows[TARGET]["platform"], "mqtt")
        self.assertEqual(api.rows[TARGET + "_oud"]["unique_id"], "legacy")
        self.assertEqual(self.run_repair(api), (1, 0, 0))

    def test_never_moves_live_or_unrelated(self):
        for api in (FakeRegistry(active=True), FakeRegistry(platform="other")):
            self.assertEqual(self.run_repair(api), (0, 0, 1))
            self.assertIn(SOURCE, api.rows)

    def test_never_moves_foreign_mqtt(self):
        api = FakeRegistry()
        api.rows[SOURCE]["unique_id"] = "unrelated"
        self.assertEqual(self.run_repair(api), (0, 0, 0))
        self.assertIn(SOURCE, api.rows)

    def test_numeric_suffix(self):
        self.assertTrue(suffix_match(TARGET + "_10", TARGET))
        self.assertFalse(suffix_match(TARGET + "_oud", TARGET))
        self.assertFalse(suffix_match(TARGET + "_1", TARGET))


if __name__ == "__main__":
    unittest.main()

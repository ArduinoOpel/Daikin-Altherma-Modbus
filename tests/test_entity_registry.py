import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "daikin_altherma_modbus"))
from entity_registry import desired_id, repair_once, old_safe, suffix_match, inactive_yaml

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

    def remove_registration(self, entity_id):
        del self.rows[entity_id]
        self.states.pop(entity_id, None)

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

    def test_yaml_restored_only(self):
        item = {"id":"sensor_electric_today", "type":"sensor", "key":"electric_today",
                "object":"warmtepomp_elektrisch_vandaag", "exact":True}
        cfg = {**CFG, "oude_yaml_registraties_vrijmaken":True}
        target = desired_id(item, cfg)
        source = target + "_2"
        for state, config_id, expected in (
                ({"state":"unavailable","attributes":{"restored":True}}, None, True),
                ({"state":"unavailable","attributes":{}}, None, False),
                ({"state":"5","attributes":{}}, None, False),
                ({"state":"unavailable","attributes":{"restored":True}}, "ui_helper", False)):
            api = FakeRegistry()
            api.rows = {target:{"platform":"utility_meter","unique_id":"yaml","config_entry_id":config_id},
                        source:{"platform":"mqtt","unique_id":cfg["node_id"]+"_"+item["id"]}}
            api.states = {target:state, source:{"state":"5"}}
            with tempfile.TemporaryDirectory() as tmp:
                result = repair_once(api, cfg, [item], Path(tmp)/"journal.jsonl", threading.Event())
            self.assertEqual(result[1], int(expected))
            self.assertEqual(api.rows[target]["platform"], "mqtt" if expected else "utility_meter")
            self.assertNotIn(target+"_oud", api.rows)

    def test_numeric_suffix(self):
        self.assertTrue(suffix_match(TARGET + "_10", TARGET))
        self.assertFalse(suffix_match(TARGET + "_oud", TARGET))
        self.assertFalse(suffix_match(TARGET + "_1", TARGET))


if __name__ == "__main__":
    unittest.main()

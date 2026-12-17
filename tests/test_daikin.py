import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"daikin_altherma_modbus"))
from registers import CATALOG,BY_ID,decode,thermal,encode,flow_l_min,limits
from statistics_local import Statistics

class RegisterTests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len([e for e in CATALOG if not e.get("derived") and not e.get("alias")]),107)
        self.assertEqual(len(BY_ID),len(CATALOG))
    def test_values(self):
        e=BY_ID["sensor_leaving_water_phe"]
        self.assertEqual(decode(e,{"input_39":3600}),36)
        self.assertIsNone(decode(e,{"input_39":32767}))
        self.assertEqual(flow_l_min(1800),18)
        self.assertEqual(flow_l_min(18),18)
    def test_cop(self):
        self.assertEqual(thermal({"input_48":1800,"input_39":3700,"input_41":3200,"input_30":1,"input_50":100,"discrete_16":False}),(6.28,6.28))
        self.assertEqual(thermal({"input_48":1800,"input_39":3700,"input_41":3200,"input_30":0,"input_50":100}),(0.0,0.0))
        self.assertEqual(thermal({"input_48":1800,"input_39":3700,"input_41":3200}), (None,None))
    def test_writes(self):
        item=BY_ID["number_weather_main_heat_write"]
        self.assertEqual(encode(item,"-2",{"holding_53":0}),65534)
        for value in ("99","nan","2.5"):
            with self.assertRaises(ValueError):encode(item,value,{"holding_53":0})
        with self.assertRaises(ValueError):encode(item,"2",{"holding_53":32766})
        item=BY_ID["number_lwt_main_heat_write"]
        self.assertEqual(limits(item,{"input_53":2500,"input_54":4500}),(25,45))
        with self.assertRaises(ValueError):encode(item,"60",{"holding_0":35,"input_53":2500,"input_54":4500})
        self.assertEqual(encode(BY_ID["switch_dhw_coil_write"],"ON",{"coil_0":False}),1)
    def test_stats(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"stats.json"
            ts=datetime(2026,1,1,12,tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp()
            s=Statistics(p,"Europe/Amsterdam",3700,ts)
            s.update(ts,2,8,False,False)
            s.update(ts+3600,2,8,True,True)
            s.update(ts+7200,2,8,False,False)
            a=s.values()
            self.assertEqual(a["electric_today"],4)
            self.assertEqual(a["thermal_today"],16)
            self.assertEqual(a["daily_cop"],4)
            self.assertEqual(a["compressor_hours_today"],1)
            self.assertEqual(a["compressor_starts_today"],1)
            self.assertEqual(a["defrost_today"],1)
            self.assertEqual(a["last_defrost_duration"],60)
            saved=Statistics(p,"Europe/Amsterdam",3700,ts+7300).values()
            self.assertEqual(saved["electric_today"],4)
    def test_gap_and_midnight(self):
        with TemporaryDirectory() as d:
            ts=datetime(2026,1,1,23,59,30,tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp()
            s=Statistics(Path(d)/"stats.json","Europe/Amsterdam",90,ts)
            s.update(ts,3.6,7.2,True,False)
            s.update(ts+60,3.6,7.2,True,False)
            self.assertAlmostEqual(s.values()["electric_today"],.03)
            self.assertAlmostEqual(s.values()["electric_total"],.06)
            s.update(ts+300,3.6,7.2,True,False)
            self.assertEqual(s.values()["electric_total"],.06)
            self.assertFalse(s.values()["stats_coverage"])

if __name__=="__main__":unittest.main()

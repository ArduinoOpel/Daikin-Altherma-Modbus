"""Register decoding and write validation, based on the supplied 2.5.2 integration."""
import math
import json
from pathlib import Path

CATALOG = json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))
BY_ID = {item["id"]: item for item in CATALOG}
HOLDING_BLOCKS = ((0,4),(5,2),(8,2),(12,4),(53,3),(57,1),(62,2),(65,4),(73,7))
INPUT_BLOCKS = ((20,3),(29,4),(34,4),(39,6),(48,13),(62,25))
UNAVAILABLE = (32766,32767)
MODES = {
 "operation": {0:"Automatisch",1:"Verwarmen",2:"Koelen"},
 "quiet": {0:"Uit",1:"Automatisch",2:"Handmatig"},
 "smart_grid": {0:"Vrij",1:"Geforceerd uit",2:"Aanbevolen aan",3:"Geforceerd aan"},
 "weather": {0:"Vast",1:"Weersafhankelijk"},
 "request": {0:"Geen",1:"Verwarmen",2:"Koelen"},
 "dhw": {0:"Naverwarmen",1:"Schema en naverwarmen",2:"Schema"},
 "fault": {0:"Geen fout",1:"Storing",2:"Waarschuwing"},
 "valve": {0:"Ruimteverwarming",1:"Warm tapwater"},
 "demand": {0:"Vrij",1:"Geforceerd uit",2:"Geforceerd aan",3:"Aanbevolen aan",4:"Gereduceerd"},
 "disinfection": {0:"Mislukt",1:"Geslaagd",2:"Vasthouden",3:"Opwarmen"},
 "unit": {0:"Gestopt",1:"Boiler opwarmen",2:"Ruimteverwarming",3:"Ruimtekoeling",4:"Actuator"},
}
UNITS = {"temp_int":("°C","temperature",None),"temp":("°C","temperature","measurement"),
 "power":("kW","power","measurement"),"pressure":("bar","pressure","measurement"),
 "flow":("L/min","volume_flow_rate","measurement"),"pump_flow":("L/min","volume_flow_rate","measurement"),
 "percent":("%",None,"measurement")}
def signed(raw):
    return raw - 65536 if raw & 0x8000 else raw
def available(raw,item):
    if raw is None: return False
    if item["table"] in ("holding","input"):
        return raw not in ((32767,) if item.get("kind") in ("error_text","error_subcode") else UNAVAILABLE)
    return True
def flow_l_min(raw):
    if raw is None or raw in UNAVAILABLE: return None
    n=signed(raw)
    if n < 0: return None
    result=n/100 if n>100 else float(n)
    return round(result,2) if result<=100 else None
def input_decimal(data,address):
    x=data.get(f"input_{address}")
    return None if x is None or x in UNAVAILABLE else signed(x)/100
def bit(data,table,address):
    raw=data.get(f"{table}_{address}")
    return bool(raw) if raw in (0,1,False,True) else None
def decode(item,data):
    raw=data.get(f'{item["table"]}_{item["address"]}')
    if not available(raw,item): return None
    typ=item["type"]
    if typ in ("binary_sensor","switch"):
        return bool(raw) if raw in (0,1,False,True) else None
    if typ=="number": return signed(raw)/item["scale"]
    if typ=="select": return item["values"].get(str(raw))
    kind=item["kind"]
    if kind=="flow": return flow_l_min(raw)
    if kind=="error_text":
        if raw in (0,32766): return "Geen fout"
        return bytes([(raw>>8)&255,raw&255]).decode("ascii",errors="replace").strip("\x00 ") or "Geen fout"
    if kind=="error_subcode": return "Geen fout" if raw==32766 else signed(raw)
    if kind in MODES: return MODES[kind].get(signed(raw),str(signed(raw)))
    val=signed(raw)/100 if kind in ("temp","power","pressure") else signed(raw)
    if kind in ("temp","temp_int") and not -200<=val<=200: return None
    return val
def thermal(data):
    flow=flow_l_min(data.get("input_48"))
    leaving,returning=input_decimal(data,39),input_decimal(data,41)
    compressor=bit(data,"input",30)
    electrical=input_decimal(data,50)
    defrost=bit(data,"discrete",16)
    if flow is None or leaving is None or returning is None or compressor is None or not(-100<=leaving<=100 and -100<=returning<=100):
        return None,None
    kw=round(flow*(leaving-returning)*4.186/60,2) if compressor else 0.0
    if abs(kw)<.01: kw=0.0
    if electrical is None: cop=None
    elif not compressor or defrost is True or bit(data,"input",34) is True or electrical<=.05 or kw<=0: cop=0.0
    else: cop=round(kw/electrical,2)
    return kw,cop
def limits(item,data):
    lo,hi=item["min"],item["max"]
    for k in ("min_address","max_address"):
        addr=item.get(k)
        if addr is None: continue
        val=input_decimal(data,addr)
        if val is not None:
            if k=="min_address": lo=max(lo,val)
            else: hi=min(hi,val)
    return lo,hi
def encode(item,payload,data):
    """Only the supplied, supported settings are permitted. No raw-register endpoint."""
    if item["type"] not in ("number","select","switch") or decode(item,data) is None:
        raise ValueError("Instelling is niet beschikbaar")
    if item["type"]=="switch":
        if payload not in ("ON","OFF"): raise ValueError("Ongeldige schakelopdracht")
        return int(payload=="ON")
    if item["type"]=="select":
        for raw,label in item["values"].items():
            if label==payload: return int(raw)
        raise ValueError("Ongeldige bedrijfsstand")
    try: number=float(payload)
    except ValueError: raise ValueError("Ongeldige numerieke instelling") from None
    lo,hi=limits(item,data)
    if not math.isfinite(number) or not lo<=number<=hi:
        raise ValueError("Waarde buiten toegestaan bereik")
    if not math.isclose(number/item["step"],round(number/item["step"]),abs_tol=1e-6):
        raise ValueError("Waarde past niet bij de toegestane stapgrootte")
    return round(number*item["scale"]) & 65535

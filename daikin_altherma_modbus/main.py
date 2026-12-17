"""Independent Daikin Modbus -> Home Assistant MQTT bridge. One serialized Modbus client."""
import json
import logging
import os
import queue
import re
import signal
import ssl
import threading
import time
import urllib.request
from pathlib import Path
from paho.mqtt import client as mqtt
from pymodbus.client import ModbusTcpClient
from registers import CATALOG,BY_ID,HOLDING_BLOCKS,INPUT_BLOCKS,UNITS,decode,limits,encode,thermal,bit,input_decimal
from statistics_local import Statistics,iso,positive
from entity_registry import desired_id, repair_names

LOG = logging.getLogger("daikin")
DATA = Path("/data")
STOP = threading.Event()
CONTROLS = {"number","switch","select"}
DIAGNOSTICS = {"modbus_connected","read_errors","last_success","last_write","stats_coverage","stats_skipped"}

def read_config():
    cfg=json.loads((DATA/"options.json").read_text(encoding="utf-8"))
    cfg.setdefault("mqtt",{})
    cfg.setdefault("statistieken",{})
    cfg.setdefault("device_id",1)
    cfg.setdefault("scan_interval",30)
    cfg.setdefault("timeout",5)
    cfg.setdefault("enable_writes",False)
    cfg.setdefault("herstel_entiteitsnamen",False)
    cfg.setdefault("oude_daikin_entiteiten_archiveren",False)
    cfg.setdefault("oude_yaml_registraties_vrijmaken",False)
    cfg.setdefault("entity_prefix","daikin_altherma_4")
    cfg.setdefault("node_id","daikin_altherma_4")
    if not str(cfg.get("host","")).strip(): raise ValueError("Vul het IP-adres van de Daikin in bij Configuratie")
    for key in ("entity_prefix","node_id"):
        if not re.fullmatch(r"[a-z0-9_]+",cfg[key]):raise ValueError(f"Ongeldige {key}")
    for key,lo,hi in (("port",1,65535),("device_id",1,247),("scan_interval",10,3600),("timeout",1,30)):
        cfg[key]=int(cfg.get(key,502 if key=="port" else lo))
        if not lo<=cfg[key]<=hi:raise ValueError(f"Ongeldige {key}")
    return cfg

def mqtt_config(cfg):
    local=cfg["mqtt"]
    if local.get("host","").strip():
        return dict(host=local["host"],port=int(local.get("port",1883)),username=local.get("username",""),
                    password=local.get("password",""),ssl=bool(local.get("tls",False)),protocol="3.1.1")
    token=os.environ.get("SUPERVISOR_TOKEN","")
    if not token:raise RuntimeError("Geen MQTT-host ingesteld en Supervisor-token ontbreekt")
    req=urllib.request.Request("http://supervisor/services/mqtt",headers={"Authorization":"Bearer "+token})
    with urllib.request.urlopen(req,timeout=10) as response:
        payload=json.load(response)
    service=payload.get("data",payload)
    if not service.get("host"):raise RuntimeError("Geen MQTT-service gevonden")
    return service

class Modbus:
    def __init__(self,cfg):
        self.device=cfg["device_id"]
        self.client=ModbusTcpClient(cfg["host"].strip(),port=cfg["port"],timeout=cfg["timeout"],retries=1)
    def connected(self):
        if not self.client.connected and not self.client.connect():raise ConnectionError("Geen Modbus-verbinding")
    def read(self,table,start,count):
        method={"holding":self.client.read_holding_registers,"input":self.client.read_input_registers,
                "discrete":self.client.read_discrete_inputs,"coil":self.client.read_coils}[table]
        result=method(start,count=count,device_id=self.device)
        if result.isError():raise IOError(f"{table} offset {start+1}: Modbus weigerde verzoek")
        values=result.bits if table in ("discrete","coil") else result.registers
        if len(values)<count:raise IOError("Onvolledig Modbus-antwoord")
        return values[:count]
    def poll(self):
        self.connected()
        data={}
        for table,blocks in (("holding",HOLDING_BLOCKS),("input",INPUT_BLOCKS),("discrete",((0,26),)),("coil",((0,3),))):
            for start,count in blocks:
                if STOP.is_set():raise InterruptedError()
                for i,value in enumerate(self.read(table,start,count)):
                    data[f"{table}_{start+i}"]=value
        return data
    def write(self,item,payload,data):
        self.connected()
        table,address=item["table"],item["address"]
        # Re-read current setting and dynamic limits before sending a command.
        check=dict(data)
        check[f"{table}_{address}"]=self.read(table,address,1)[0]
        if item["type"]=="number":
            for k in ("min_address","max_address"):
                addr=item.get(k)
                if addr is not None:check[f"input_{addr}"]=self.read("input",addr,1)[0]
        raw=encode(item,payload,check)
        if check[f"{table}_{address}"]==raw:return raw
        if table=="holding":response=self.client.write_register(address,raw,device_id=self.device)
        elif table=="coil":response=self.client.write_coil(address,bool(raw),device_id=self.device)
        else:raise ValueError("Register is alleen-lezen")
        if response.isError():raise IOError("Daikin heeft de schrijfopdracht geweigerd")
        for _ in range(3):
            time.sleep(.25)
            value=self.read(table,address,1)[0]
            if value==raw:return value
        raise IOError("Daikin heeft de schrijfopdracht niet bevestigd")

class Bridge:
    def __init__(self,cfg,service):
        self.cfg=cfg
        self.node=cfg["node_id"]
        self.topic=f"daikin_modbus/{self.node}"
        self.discovery=cfg["mqtt"].get("discovery_prefix","homeassistant").strip("/")
        if not self.discovery or any(x in self.discovery for x in ("#","+","\x00")):raise ValueError("Ongeldig MQTT discovery-prefix")
        self.commands=queue.Queue(maxsize=32)
        self.republish=threading.Event()
        self.connected=threading.Event()
        self.discovery_cache={}
        self.value_cache={}
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=f"daikin-modbus-{self.node}",
            protocol=mqtt.MQTTv31 if service.get("protocol")=="3.1" else mqtt.MQTTv311)
        if service.get("username"):self.client.username_pw_set(service["username"],service.get("password"))
        if service.get("ssl"):self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        self.client.will_set(self.topic+"/bridge","offline",qos=1,retain=True)
        self.client.on_connect=self.on_connect
        self.client.on_disconnect=self.on_disconnect
        self.client.on_message=self.on_message
        self.client.reconnect_delay_set(min_delay=1,max_delay=30)
        self.client.connect_async(service["host"],int(service.get("port",1883)),60)
        self.client.loop_start()
    def on_connect(self,client,userdata,flags,reason_code,properties):
        if reason_code.is_failure:
            LOG.warning("MQTT-verbinding geweigerd (%s)",reason_code);return
        self.connected.set()
        client.publish(self.topic+"/bridge","offline",qos=1,retain=True)
        client.subscribe(self.discovery+"/status",qos=1)
        if self.cfg["enable_writes"]:client.subscribe(self.topic+"/set/+",qos=1)
        self.republish.set()
        LOG.info("MQTT verbonden")
    def on_disconnect(self,client,userdata,flags,reason_code,properties):
        self.connected.clear()
        # Clear any queued commands when connectivity changes; never execute retained commands.
        while True:
            try:self.commands.get_nowait()
            except queue.Empty:break
        LOG.warning("MQTT verbinding verbroken")
    def on_message(self,client,userdata,msg):
        if msg.topic==self.discovery+"/status":
            if msg.payload==b"online":self.republish.set()
            return
        if not self.cfg["enable_writes"] or msg.retain:return
        prefix=self.topic+"/set/"
        if not msg.topic.startswith(prefix):return
        key=msg.topic[len(prefix):]
        if key not in BY_ID or BY_ID[key]["type"] not in CONTROLS:return
        try:
            if len(msg.payload)>256:return
            payload=msg.payload.decode("utf-8").strip()
            self.commands.put_nowait((time.monotonic(),key,payload))
        except (UnicodeError,queue.Full):LOG.warning("MQTT-opdracht geweigerd (wachtrij vol of ongeldig)")
    def config_topic(self,item):
        return f'{self.discovery}/{item["type"]}/{self.node}/{item["id"]}/config'
    def publish(self,topic,value,qos=1):
        if self.connected.is_set():return self.client.publish(topic,value,qos=qos,retain=True)
        return None
    def config_for(self,item,data):
        key=item["id"];typ=item["type"]
        obj={"name":item["name"],"unique_id":f'{self.node}_{key}',"default_entity_id":desired_id(item,self.cfg),
             "state_topic":self.topic+"/state/"+key,
             "availability":[{"topic":self.topic+"/bridge"},{"topic":self.topic+"/available/"+key}],
             "availability_mode":"all","device":{"identifiers":[f"daikin_modbus_{self.node}"],"name":"Daikin Altherma 4 R290 All Electric",
             "manufacturer":"Daikin","model":"Altherma 4 R290 All Electric","sw_version":"1.0.2"}}
        if typ in CONTROLS:
            obj["command_topic"]=self.topic+"/set/"+key
            obj["optimistic"]=False
        if typ in ("binary_sensor","switch"):obj.update(payload_on="ON",payload_off="OFF")
        if typ=="number":
            lo,hi=limits(item,data);obj.update(min=lo,max=hi,step=item["step"],mode="box",unit_of_measurement=item["unit"])
        if typ=="select":obj["options"]=list(item["values"].values())
        if typ=="binary_sensor" and item.get("problem"):obj["device_class"]="problem"
        if typ=="sensor":
            unit,cls,state=UNITS.get(item.get("kind"),(item.get("unit"),item.get("device_class"),item.get("state_class")))
            for k,v in (("unit_of_measurement",unit),("device_class",cls),("state_class",state)):
                if v:obj[k]=v
        if typ=="binary_sensor" and item.get("device_class"):obj["device_class"]=item["device_class"]
        if item["key"] in DIAGNOSTICS:obj["entity_category"]="diagnostic"
        return obj
    def update(self,data,derived,force=False):
        if not self.connected.is_set():return
        if force:
            self.discovery_cache.clear()
            self.value_cache.clear()
            for item in CATALOG:
                if item["type"] in CONTROLS and not self.cfg["enable_writes"]:
                    self.publish(self.config_topic(item),"")
        for item in CATALOG:
            typ,key=item["type"],item["id"]
            if typ in CONTROLS and not self.cfg["enable_writes"]:continue
            val=derived.get(item["key"]) if item.get("derived") else decode(item,data)
            if val is not None or item.get("derived") or item.get("kind") in ("error_text","error_subcode"):
                config=json.dumps(self.config_for(item,data),ensure_ascii=False,sort_keys=True)
                if self.discovery_cache.get(key)!=config:
                    self.publish(self.config_topic(item),config);self.discovery_cache[key]=config
            available="online" if val is not None else "offline"
            state=("ON" if val else "OFF") if isinstance(val,bool) else str(val) if val is not None else None
            previous=self.value_cache.get(key)
            if previous is None or previous[0]!=available:self.publish(self.topic+"/available/"+key,available)
            if val is not None and (previous is None or previous[1]!=state):self.publish(self.topic+"/state/"+key,state)
            self.value_cache[key]=(available,state)
        self.publish(self.topic+"/bridge","online")
    def close(self):
        if self.connected.is_set():
            msg=self.publish(self.topic+"/bridge","offline")
            try:
                if msg:msg.wait_for_publish(timeout=2)
            except RuntimeError:pass
        self.client.disconnect()
        self.client.loop_stop()

def main():
    cfg=read_config()
    sconf=cfg["statistieken"]
    gap=int(sconf.get("max_meetgat_seconden",0)) or cfg["scan_interval"]*3
    if gap < cfg["scan_interval"]:raise ValueError("Maximaal meetgat moet minimaal het meetinterval zijn")
    # A different configured node gets its own meter file; changing host/device must never mix installations.
    import hashlib
    target_hash=hashlib.sha256(f'{cfg["host"]}:{cfg["port"]}:{cfg["device_id"]}'.encode()).hexdigest()[:12]
    stats=Statistics(DATA/f"statistieken_{cfg['node_id']}_{target_hash}.json",sconf.get("tijdzone","Europe/Amsterdam"),gap,time.time())
    while not STOP.is_set():
        try: service=mqtt_config(cfg);break
        except Exception as exc:
            LOG.warning("MQTT-service niet beschikbaar (%s); nieuwe poging over 15 s",type(exc).__name__)
            STOP.wait(15)
    if STOP.is_set():return
    bridge=Bridge(cfg,service)
    modbus=Modbus(cfg)
    last_data={};last_ok=0.0;last_stamp=None;errors=0;last_write="Nog geen schrijfopdracht";online=False
    derived={};next_poll=0.0;repair_started=False
    LOG.info("Daikin Modbus add-on 1.0.2; schrijven %s","toegestaan" if cfg["enable_writes"] else "uitgeschakeld")
    try:
        while not STOP.is_set():
            now=time.monotonic()
            if now>=next_poll:
                try:
                    last_data=modbus.poll()
                    last_ok=time.monotonic();last_stamp=iso(time.time());online=True
                except Exception as exc:
                    errors+=1;online=False;last_data={};modbus.client.close()
                    LOG.warning("Modbus uitlezen mislukt (%s): %s",type(exc).__name__,exc)
                kw,cop=thermal(last_data)
                electrical=input_decimal(last_data,50);comp=bit(last_data,"input",30);defrost=bit(last_data,"discrete",16)
                stats.update(time.time(),electrical,kw,comp,defrost)
                derived=stats.values()
                derived.update(thermal_power_heat_pump=kw,cop=cop,electric_for_meter=None if electrical is None else positive(electrical)*1000,
                    thermal_for_meter=None if kw is None else positive(kw)*1000,defrost_active=defrost,
                    modbus_connected=online,read_errors=errors,last_success=last_stamp,last_write=last_write)
                bridge.update(last_data,derived,force=bridge.republish.is_set());bridge.republish.clear()
                next_poll=time.monotonic()+cfg["scan_interval"]
            elif bridge.republish.is_set():
                bridge.republish.clear();bridge.update(last_data,derived,force=True)
            if not repair_started and cfg["herstel_entiteitsnamen"] and online and bridge.connected.is_set():
                repair_started=True
                threading.Thread(target=repair_names,args=(cfg,CATALOG,DATA,STOP),daemon=True).start()
            try:queued,key,payload=bridge.commands.get(timeout=min(.3,max(.01,next_poll-time.monotonic())))
            except queue.Empty:continue
            if not cfg["enable_writes"] or not bridge.connected.is_set() or time.monotonic()-queued>max(10,min(cfg["scan_interval"],60)):
                continue
            item=BY_ID[key]
            try:
                if not online or time.monotonic()-last_ok>cfg["scan_interval"]+cfg["timeout"]:
                    raise ValueError("Geen actuele Modbus-verbinding")
                value=modbus.write(item,payload,last_data)
                last_data[f'{item["table"]}_{item["address"]}']=value
                last_write=item["name"]+": bevestigd"
                LOG.info("Schrijfopdracht bevestigd: %s",item["name"])
            except Exception as exc:
                last_write=item["name"]+": niet bevestigd"
                LOG.warning("Schrijfopdracht geweigerd: %s (%s)",item["name"],type(exc).__name__)
                # A failed command must never be shown optimistically.
                next_poll=0.0
            derived["last_write"]=last_write
            bridge.update(last_data,derived)
    finally:
        modbus.client.close()
        bridge.close()
        LOG.info("Daikin add-on gestopt")

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM,lambda *_:STOP.set())
    signal.signal(signal.SIGINT,lambda *_:STOP.set())
    try:main()
    except Exception as exc:
        LOG.error("Add-on gestopt: %s",exc)
        raise SystemExit(1)

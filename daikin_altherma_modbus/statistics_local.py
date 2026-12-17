"""Persistent local daily statistics. Gaps are not retroactively estimated."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import json
import math
import os
import logging
LOG=logging.getLogger(__name__)

def date(ts,zone): return datetime.fromtimestamp(ts,zone).date().isoformat()
def iso(ts): return datetime.fromtimestamp(ts,timezone.utc).isoformat()
def midnight_after(ts,zone):
    d=datetime.fromtimestamp(ts,zone).date()+timedelta(days=1)
    return datetime.combine(d,datetime.min.time(),tzinfo=zone).timestamp()
def positive(value):
    return max(0.,value) if isinstance(value,(int,float)) and math.isfinite(value) else None
def fresh_day(day,complete=False):
    return {"day":day,"electric":0.0,"thermal":0.0,"seconds":0.0,"starts":0,"defrosts":0,
            "skipped":0.0,"complete":complete,"electric_seen":False,"thermal_seen":False,
            "compressor_seen":False,"defrost_seen":False}
class Statistics:
    def __init__(self,path,zone,max_gap,now):
        self.path=Path(path);self.zone=ZoneInfo(zone);self.max_gap=max_gap
        self.prev=None;self.defrost_start=None
        self.total_e=0.0;self.total_t=0.0;self.last_end=None;self.last_duration=None
        self.daily=fresh_day(date(now,self.zone))
        try:
            old=json.loads(self.path.read_text(encoding="utf-8"))
            self.total_e=float(old["total_e"]);self.total_t=float(old["total_t"])
            if not all(math.isfinite(x) and x>=0 for x in (self.total_e,self.total_t)): raise ValueError("invalid totals")
            self.last_end=old.get("last_end");self.last_duration=old.get("last_duration")
            if old["daily"]["day"]==self.daily["day"]:
                self.daily=old["daily"]
                self.daily["complete"]=False # no measurements while the app was stopped
                last=old.get("saved_at")
                if isinstance(last,(int,float)) and now>last:
                    self.daily["skipped"]+=now-last
        except FileNotFoundError: pass
        except (ValueError,TypeError,KeyError,OSError) as exc:
            # Never silently replace a damaged energy meter (would reset total energy).
            raise RuntimeError("Statistiekenbestand onleesbaar; maak een back-up en herstel het") from exc
    def save(self,ts):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.path.with_suffix(".tmp")
        with temp.open("w",encoding="utf-8") as file:
            json.dump({"total_e":self.total_e,"total_t":self.total_t,"daily":self.daily,
                       "last_end":self.last_end,"last_duration":self.last_duration,"saved_at":ts},file,allow_nan=False)
            file.flush();os.fsync(file.fileno())
        os.replace(temp,self.path)
    def ensure_day(self,ts,complete=False):
        day=date(ts,self.zone)
        if day!=self.daily["day"]: self.daily=fresh_day(day,complete)
    def update(self,ts,electric,thermal,compressor,defrost):
        electrical=positive(electric);heat=positive(thermal)
        p=self.prev
        good=p is not None and 0<ts-p[0]<=self.max_gap
        if p is not None and ts>p[0]:
            start=p[0]
            # Split the left-held measurements at the actual local midnight (including DST).
            while start<ts:
                end=min(ts,midnight_after(start,self.zone));seconds=end-start
                self.ensure_day(start,good)
                if good:
                    if p[1] is not None and electrical is not None:
                        amount=p[1]*seconds/3600;self.daily["electric"]+=amount;self.total_e+=amount;self.daily["electric_seen"]=True
                    if p[2] is not None and heat is not None:
                        amount=p[2]*seconds/3600;self.daily["thermal"]+=amount;self.total_t+=amount;self.daily["thermal_seen"]=True
                    if p[3] is True and compressor is not None:self.daily["seconds"]+=seconds
                    if p[3] is not None and compressor is not None:self.daily["compressor_seen"]=True
                    if p[4] is not None and defrost is not None:self.daily["defrost_seen"]=True
                if not good or any(v is None for v in (p[1],p[2],p[3],p[4],electrical,heat,compressor,defrost)):
                    self.daily["complete"]=False;self.daily["skipped"]+=seconds
                start=end
        self.ensure_day(ts,good)
        if good and p[3] is False and compressor is True:self.daily["starts"]+=1
        if good and p[4] is False and defrost is True:
            self.daily["defrosts"]+=1;self.defrost_start=ts
        elif good and p[4] is True and defrost is False and self.defrost_start is not None:
            self.last_end=iso(ts);self.last_duration=round((ts-self.defrost_start)/60,2);self.defrost_start=None
        elif not good or defrost is None:self.defrost_start=None
        for key,val in (("electric_seen",electrical),("thermal_seen",heat),("compressor_seen",compressor),("defrost_seen",defrost)):
            if val is not None:self.daily[key]=True
        self.prev=(ts,electrical,heat,compressor,defrost)
        self.save(ts)
    def values(self):
        d=self.daily
        e=d["electric"] if d["electric_seen"] else None
        t=d["thermal"] if d["thermal_seen"] else None
        return {"electric_total":round(self.total_e,4),"thermal_total":round(self.total_t,4),
            "electric_today":None if e is None else round(e,4),"thermal_today":None if t is None else round(t,4),
            "compressor_hours_today":round(d["seconds"]/3600,3) if d["compressor_seen"] else None,
            "compressor_starts_today":d["starts"] if d["compressor_seen"] else None,
            "defrost_today":d["defrosts"] if d["defrost_seen"] else None,
            "daily_cop":round(t/e,2) if e is not None and t is not None and e>.01 else None,
            "last_defrost":self.last_end,"last_defrost_duration":self.last_duration,
            "stats_coverage":d["complete"],"stats_skipped":round(d["skipped"]/60,1)}

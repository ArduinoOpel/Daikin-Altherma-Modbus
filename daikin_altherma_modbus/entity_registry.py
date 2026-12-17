"""Opt-in repair of entity registry names after migration from the old integration."""
import json
import logging
import os
import re
import time
from pathlib import Path

LOG = logging.getLogger("daikin")
CONTROLS = {"number", "switch", "select"}
LEGACY_HELPERS = {
    "electric_for_meter": "template", "thermal_for_meter": "template",
    "electric_total": "integration", "thermal_total": "integration",
    "electric_today": "utility_meter", "thermal_today": "utility_meter",
    "compressor_hours_today": "history_stats", "compressor_starts_today": "history_stats",
    "defrost_today": "history_stats", "defrost_active": "template",
}


def desired_id(item, cfg):
    obj = item["object"] if item.get("exact") else cfg["entity_prefix"] + "_" + item["object"]
    return item["type"] + "." + obj


def own(entry, item, cfg):
    return bool(entry and entry.get("platform") == "mqtt"
                and entry.get("unique_id") == cfg["node_id"] + "_" + item["id"])


def state_value(state):
    return state.get("state") if isinstance(state, dict) else state


def restored_state(state):
    return (isinstance(state, dict) and state.get("state") == "unavailable"
            and state.get("attributes", {}).get("restored") is True)


def inactive_yaml(entry, item, state):
    # Only the ten exact YAML helper IDs that this add-on replaces.
    # A config entry may be a UI-created helper; leave it alone.
    if not (entry and item.get("exact") and item["key"] in LEGACY_HELPERS
            and entry.get("platform") == LEGACY_HELPERS[item["key"]]
            and not entry.get("config_entry_id")):
        return False
    return state is None or restored_state(state) or (
        bool(entry.get("disabled_by")) and state_value(state) in ("unavailable", "unknown"))


def old_safe(entry, item, state, disabled_configs):
    if not entry:
        return False
    platform = entry.get("platform")
    if platform != "daikin_altherma_modbus":
        return False
    # Never displace a live entity, even if its integration was reported disabled.
    if state is not None and state_value(state) not in ("unavailable", "unknown"):
        return False
    return (state is None or restored_state(state) or bool(entry.get("disabled_by"))
            or entry.get("config_entry_id") in disabled_configs)


def suffix_match(entity_id, target):
    return re.fullmatch(re.escape(target) + r"_(?:[2-9]|[1-9][0-9]+)", entity_id) is not None


def archive_id(target, occupied):
    candidate = target + "_oud"
    n = 2
    while candidate in occupied:
        candidate = target + "_oud_" + str(n)
        n += 1
    return candidate


class APIError(RuntimeError):
    pass


class Registry:
    def __init__(self):
        self.ws = None
        self.seq = 0

    def __enter__(self):
        from websocket import create_connection
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            raise APIError("Geen Supervisor-token")
        self.ws = create_connection("ws://supervisor/core/websocket", timeout=15)
        try:
            if json.loads(self.ws.recv()).get("type") != "auth_required":
                raise APIError("Onverwachte reactie van Home Assistant")
            self.ws.send(json.dumps({"type": "auth", "access_token": token}))
            if json.loads(self.ws.recv()).get("type") != "auth_ok":
                raise APIError("Geen toegang tot het Home Assistant-register")
            return self
        except Exception:
            self.ws.close()
            raise

    def __exit__(self, *args):
        if self.ws:
            self.ws.close()

    def call(self, kind, **kwargs):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "type": kind, **kwargs}))
        while True:
            result = json.loads(self.ws.recv())
            if result.get("id") != self.seq:
                continue
            if not result.get("success"):
                raise APIError(result.get("error", {}).get("code", "onbekende API-fout"))
            return result.get("result")

    def snapshot(self):
        rows = self.call("config/entity_registry/list")
        states = {s["entity_id"]: s for s in self.call("get_states")}
        return {r["entity_id"]: r for r in rows}, states

    def details(self, entity_ids):
        try:
            return self.call("config/entity_registry/get_entries", entity_ids=list(entity_ids))
        except APIError as exc:
            if str(exc) != "unknown_command":
                raise
            entries = {}
            for entity_id in entity_ids:
                try:
                    entries[entity_id] = self.call("config/entity_registry/get", entity_id=entity_id)
                except APIError as error:
                    if str(error) not in ("not_found", "not_found_error"):
                        raise
                    entries[entity_id] = None
            return entries

    def disabled_configs(self):
        try:
            rows = self.call("config_entries/get", domain="daikin_altherma_modbus")
            return {r["entry_id"] for r in rows if r.get("disabled_by")}
        except APIError:
            return set()

    def remove_registration(self, entity_id):
        # Registry only: never call recorder.purge_entities or clear_statistics.
        self.call("config/entity_registry/remove", entity_id=entity_id)

    def rename(self, old, new):
        self.call("config/entity_registry/update", entity_id=old, new_entity_id=new)


def journal(path, **record):
    # Local, append-only recovery log. No credentials or global registry dump.
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps({"time": time.time(), **record}, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())


def repair_once(api, cfg, catalog, path, stop):
    rows, states = api.snapshot()
    disabled_configs = api.disabled_configs()
    occupied = set(rows) | set(states)
    repaired = blocked = correct = 0
    for item in catalog:
        if stop.is_set():
            break
        if item["type"] in CONTROLS and not cfg["enable_writes"]:
            continue
        target = desired_id(item, cfg)
        candidates = [eid for eid in rows if suffix_match(eid, target)]
        # Never rename arbitrary customized IDs. Verify exact MQTT identity.
        if not candidates:
            if own(rows.get(target), item, cfg):
                correct += 1
            continue
        full = api.details([target, *candidates])
        existing = full.get(target)
        if own(existing, item, cfg):
            correct += 1
            continue
        matches = [eid for eid in candidates if own(full.get(eid), item, cfg)]
        if len(matches) != 1:
            continue
        source = matches[0]
        if full[source].get("disabled_by"):
            LOG.warning("Entiteitsnaam geblokkeerd: %s is zelf uitgeschakeld", source)
            blocked += 1
            continue
        archive = None
        if target in occupied:
            if item.get("exact") and item["key"] in LEGACY_HELPERS:
                # Name migration of YAML helpers must not rename the Recorder ID.
                # Remove only a confirmed orphaned registry entry; old history
                # stays on the original ID. Recheck state immediately before removal.
                if cfg.get("oude_yaml_registraties_vrijmaken") and inactive_yaml(existing, item, states.get(target)):
                    fresh_rows, fresh_states = api.snapshot()
                    fresh = api.details([target, source])
                    current = fresh.get(target)
                    if (not current or current.get("unique_id") != existing.get("unique_id")
                            or not own(fresh.get(source), item, cfg)
                            or fresh[source].get("disabled_by")
                            or not inactive_yaml(current, item, fresh_states.get(target))):
                        LOG.warning("YAML-registratie gewijzigd tijdens controle: %s", target)
                        blocked += 1
                        continue
                    journal(path, action="yaml_registry_remove_pending", source=target,
                            destination=source, registration=current)
                    api.remove_registration(target)
                    journal(path, action="yaml_registry_removed", source=target)
                    LOG.info("Oude YAML-registratie vrijgemaakt; Recorder-historie behouden: %s", target)
                    occupied.discard(target)
                else:
                    state = states.get(target)
                    LOG.warning("YAML-entiteitsnaam geblokkeerd: %s (platform=%s, status=%s, restored=%s, config_entry=%s, vrijmaken=%s)",
                                target, (existing or {}).get("platform", "geen"),
                                state_value(state), restored_state(state),
                                bool((existing or {}).get("config_entry_id")),
                                bool(cfg.get("oude_yaml_registraties_vrijmaken")))
                    blocked += 1
                    continue
            else:
                if (not cfg.get("oude_daikin_entiteiten_archiveren")
                        or not old_safe(existing, item, states.get(target), disabled_configs)):
                    LOG.warning("Entiteitsnaam geblokkeerd: %s (oude entiteit nog actief of niet van Daikin)", target)
                    blocked += 1
                    continue
                archive = archive_id(target, occupied)
                journal(path, action="archive_pending", source=target, destination=archive)
                api.rename(target, archive)
                journal(path, action="archived", source=target, destination=archive)
                occupied.discard(target)
                occupied.add(archive)
        journal(path, action="rename_pending", source=source, destination=target)
        try:
            api.rename(source, target)
        except APIError:
            # A rejected rename is reversible; never overwrite another entity.
            if archive:
                check = api.details([archive, target])
                if check.get(target) is None and check.get(archive) and (
                        check[archive].get("unique_id") == existing.get("unique_id")
                        and check[archive].get("platform") == existing.get("platform")):
                    api.rename(archive, target)
                    journal(path, action="archive_reverted", source=archive, destination=target)
            raise
        journal(path, action="renamed", source=source, destination=target)
        occupied.discard(source)
        occupied.add(target)
        LOG.info("Entiteitsnaam hersteld: %s -> %s", source, target)
        repaired += 1
    return correct, repaired, blocked


def repair_names(cfg, catalog, data_dir, stop):
    path = Path(data_dir) / "entiteitsnamen_herstel.jsonl"
    # Allow retained discovery messages to be processed, then retry briefly.
    for delay in (10, 20, 40):
        if stop.wait(delay):
            return
        try:
            with Registry() as api:
                correct, repaired, blocked = repair_once(api, cfg, catalog, path, stop)
            LOG.info("Entiteitsnamen: %d correct, %d hersteld, %d geblokkeerd", correct, repaired, blocked)
        except Exception as exc:
            LOG.warning("Entiteitsnaamherstel niet voltooid (%s); controleer HA-toegang en logboek", type(exc).__name__)
    LOG.info("Entiteitsnaamherstel afgerond; zet de herstelopties weer uit.")

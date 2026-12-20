from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 2
CLIMATE_STORE_KEY = f"{DOMAIN}.toda_climates_store"

ACTIVE_INPUT_BOOLEAN = "input_boolean.toda_actief"
SELECTED_CLIMATES_SENSOR = "sensor.toda_selected_climates"
MODE_SELECT = "input_select.toda_schedule_modes"
GATE_DEFAULT_ENTITY = "binary_sensor.heo_write_allowed"
ACTION_OPTIONS = {"➕ Toevoegen", "➖ Verwijderen", "✏️ Hernoemen", "kies"}
OFF_OVERRIDE_HOURS = 4


def _clean_mode(mode: str | None) -> str | None:
    if not mode or not isinstance(mode, str):
        return None
    mode = mode.strip()
    if not mode or mode in ACTION_OPTIONS or mode in ("unknown", "unavailable"):
        return None
    return mode


def _runtime_mode_from_store(stored: dict) -> str | None:
    root = (stored.get("climate_schedules") or {}).get(stored.get("active_climate_schedule", "default"), {})
    return _clean_mode(root.get("active_runtime_mode"))


def _entry_data(hass: HomeAssistant) -> dict:
    domain_data = hass.data.get(DOMAIN, {})
    for value in domain_data.values():
        if isinstance(value, dict) and isinstance(value.get("ui"), dict):
            return value
    return {}


def _toda_selected_climates(hass: HomeAssistant, active_map: dict | None = None) -> list[str]:
    """Climate entiteiten waarop ToDa mag sturen.

    Leeg tenzij de gebruiker ToDa expliciet activeert EN er een selectie is.
    """
    if not hass.states.is_state(ACTIVE_INPUT_BOOLEAN, "on"):
        return []

    if active_map is not None:
        return [e for e, enabled in (active_map or {}).items() if enabled and isinstance(e, str)]

    state = hass.states.get(SELECTED_CLIMATES_SENSOR)
    if state is None:
        return []

    entities = state.attributes.get("entities") or []
    return [entity for entity in entities if isinstance(entity, str) and entity]


def _now_hhmm() -> str:
    return datetime.now().strftime("%H:%M")


def _today_name() -> str:
    return datetime.now().strftime("%A").lower()


def _time_in_block(now: str, start: str, end: str) -> bool:
    return start <= now < end


def _seconds_to_next_quarter() -> int:
    now = datetime.now()
    minute = (now.minute // 15 + 1) * 15
    if minute == 60:
        next_tick = now.replace(hour=now.hour + 1, minute=0, second=0, microsecond=0)
    else:
        next_tick = now.replace(minute=minute, second=0, microsecond=0)
    return int((next_tick - now).total_seconds())


def _norm(val):
    if isinstance(val, list):
        return tuple(_norm(v) for v in val)
    if isinstance(val, dict):
        return tuple(sorted((k, _norm(v)) for k, v in val.items()))
    return val


def _hvac_modes(state) -> list[str]:
    attrs = state.attributes if state else {}
    modes = attrs.get("hvac_modes")
    if isinstance(modes, list):
        return [m for m in modes if isinstance(m, str)]
    return []


def _min_temp(state):
    attrs = state.attributes if state else {}
    val = attrs.get("min_temp")
    return val if isinstance(val, (int, float)) else None


def _is_offish_state(state) -> bool:
    if state is None:
        return False
    if state.state in ("off", "unavailable", "unknown"):
        return state.state == "off"
    # some thermostats report hvac_action off but state heat; treat explicit hvac_mode off
    hvac = (state.attributes or {}).get("hvac_mode")
    return hvac == "off"


def _matches_off_target(state) -> bool:
    if state is None:
        return False
    attrs = state.attributes or {}
    modes = _hvac_modes(state)
    if "off" in modes:
        return state.state == "off" or attrs.get("hvac_mode") == "off"
    min_t = _min_temp(state)
    if min_t is None:
        return False
    cur = attrs.get("temperature")
    try:
        return cur is not None and float(cur) == float(min_t)
    except (TypeError, ValueError):
        return False


def _current_setting_signature(state) -> tuple:
    if state is None:
        return ("missing",)
    attrs = state.attributes or {}
    # relevant settings a user can change
    return (
        state.state,
        _norm(attrs.get("temperature")),
        _norm(attrs.get("target_temp_low")),
        _norm(attrs.get("target_temp_high")),
        _norm(attrs.get("hvac_mode")),
        _norm(attrs.get("fan_mode")),
        _norm(attrs.get("swing_mode")),
        _norm(attrs.get("preset_mode")),
        _norm(attrs.get("humidity")),
    )


async def async_start_scheduler(hass: HomeAssistant) -> None:
    store = Store(hass, STORE_VERSION, CLIMATE_STORE_KEY)
    gate_state = {"skipped_total": 0, "last_reason": None, "last_entity": None, "last_checked": None}
    # runtime control state (memory + persisted in hass.data for listeners)
    rt = hass.data.setdefault(DOMAIN, {})
    rt.setdefault("scheduler_force", False)
    rt.setdefault("last_applied", {})  # entity_id -> signature
    rt.setdefault("off_override_until", {})  # entity_id -> iso str
    rt.setdefault("off_override_unsub", {})  # entity_id -> cancel
    rt.setdefault("suppress_entity_until", {})  # entity_id -> monotonic deadline
    last_mode: dict[str, str | None] = {"mode": None}

    def _gate_entity_id() -> str:
        ui = _entry_data(hass).get("ui", {})
        ent = ui.get("heo_gate_entity")
        return ent if isinstance(ent, str) and ent else GATE_DEFAULT_ENTITY

    def _gate_on() -> bool:
        return bool(_entry_data(hass).get("ui", {}).get("heo_gate"))

    def _gate_allows(entity_id: str) -> tuple[bool, str]:
        """(allowed, reason). Fail-safe: allow bij ontbrekende/onbekende gate."""
        gate_entity = _gate_entity_id()
        st = hass.states.get(gate_entity)
        if st is None:
            return True, f"missing:{gate_entity}"
        if st.state in ("unknown", "unavailable"):
            return True, f"{st.state}:{gate_entity}"
        if st.state in ("on", "true", "open"):
            denied = (st.attributes or {}).get("denied")
            if isinstance(denied, list) and entity_id in denied:
                return False, f"denied:{gate_entity}"
            return True, f"allow:{gate_entity}"
        return False, f"blocked:{gate_entity}:{st.state}"

    def _publish_gate(status: str, reason: str | None = None, entity_id: str | None = None) -> None:
        gate_entity = _gate_entity_id()
        gate_state["last_checked"] = datetime.now().isoformat()
        if reason is not None:
            gate_state["last_reason"] = reason
        if entity_id is not None:
            gate_state["last_entity"] = entity_id
        payload = {
            "gate_enabled": _gate_on(),
            "gate_entity": gate_entity,
            "reason": gate_state.get("last_reason"),
            "last_entity": gate_state.get("last_entity"),
            "last_checked": gate_state.get("last_checked"),
            "skipped_total": gate_state.get("skipped_total", 0),
            "friendly_name": "ToDa HEO gate",
        }
        st = hass.states.get(gate_entity)
        if st:
            payload["gate_entity_state"] = st.state
            if isinstance((st.attributes or {}).get("denied"), list):
                payload["denied"] = st.attributes.get("denied")
        hass.states.async_set("sensor.toda_heo_gate", status, payload)

    def _mark_suppress(entity_id: str, seconds: float = 8.0) -> None:
        # ignore our own resulting state changes for a short window
        import time as _time
        rt.setdefault("suppress_entity_until", {})[entity_id] = _time.monotonic() + seconds

    def _is_suppressed(entity_id: str) -> bool:
        import time as _time
        until = rt.get("suppress_entity_until", {}).get(entity_id)
        return bool(until and until > _time.monotonic())

    async def _async_climate_write(entity_id: str, *, service: str, data: dict, active_map: dict | None = None, reason: str = "") -> bool:
        """Enige plek waar ToDa naar het climate-domein schrijft. Return True als uitgevoerd."""
        if not _toda_selected_climates(hass, active_map=active_map):
            _LOGGER.debug("Scheduler: climate.%s geblokkeerd (ToDa niet actief of geen selectie)", service)
            return False

        if _gate_on():
            allowed, greason = _gate_allows(entity_id)
            if allowed:
                if greason.startswith("missing:") or greason.startswith("unknown:") or greason.startswith("unavailable:"):
                    _LOGGER.warning("HEO gate ontbreekt/onbekend (%s); fail-safe allow voor %s", greason, entity_id)
                    _publish_gate("allow-unknown", greason, entity_id)
                else:
                    _publish_gate("allow", greason, entity_id)
            else:
                gate_state["skipped_total"] = gate_state.get("skipped_total", 0) + 1
                _LOGGER.info("HEO gate blokkeert %s (reden=%s)", entity_id, greason)
                _publish_gate("blocked", greason, entity_id)
                return False

        _mark_suppress(entity_id)
        payload = {"entity_id": entity_id}
        payload.update(data)
        await hass.services.async_call("climate", service, payload, blocking=False)
        _LOGGER.info("Scheduler: climate.%s %s %s (%s)", service, entity_id, data, reason)
        return True

    async def _apply_off(entity_id: str, active_map: dict | None = None, reason: str = "off-mode") -> bool:
        state = hass.states.get(entity_id)
        modes = _hvac_modes(state)
        if "off" in modes:
            return await _async_climate_write(entity_id, service="turn_off", data={}, active_map=active_map, reason=reason)
        min_t = _min_temp(state)
        if min_t is not None:
            return await _async_climate_write(entity_id, service="set_temperature", data={"temperature": min_t}, active_map=active_map, reason=reason + ":min_temp")
        # geen min_temp bekend: probeer toch turn_off (sommige integraties accepteren dit)
        _LOGGER.warning("Scheduler: %s heeft geen hvac 'off' en geen min_temp; probeer turn_off", entity_id)
        return await _async_climate_write(entity_id, service="turn_off", data={}, active_map=active_map, reason=reason + ":fallback")

    def _cancel_off_timer(entity_id: str) -> None:
        unsub = rt.get("off_override_unsub", {}).pop(entity_id, None)
        if unsub:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        rt.get("off_override_until", {}).pop(entity_id, None)

    def _clear_all_off_timers() -> None:
        for eid in list(rt.get("off_override_unsub", {}).keys()):
            _cancel_off_timer(eid)
        rt.get("off_override_until", {}).clear()

    async def _notify_off_restored(entity_id: str) -> None:
        name = entity_id
        st = hass.states.get(entity_id)
        if st and st.attributes.get("friendly_name"):
            name = str(st.attributes.get("friendly_name"))
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "ToDa: off-stand hersteld",
                "message": f"{name} was gewijzigd tijdens 'off'-mode en is na {OFF_OVERRIDE_HOURS} uur automatisch teruggezet naar de off-stand.",
                "notification_id": f"toda_off_restore_{entity_id.replace('.', '_')}",
            },
            blocking=False,
        )

    def _schedule_off_restore(entity_id: str) -> None:
        # reset bestaande timer
        _cancel_off_timer(entity_id)
        when = dt_util.utcnow() + timedelta(hours=OFF_OVERRIDE_HOURS)
        rt.setdefault("off_override_until", {})[entity_id] = when.isoformat()

        async def _fire(_now):
            rt.get("off_override_unsub", {}).pop(entity_id, None)
            rt.get("off_override_until", {}).pop(entity_id, None)
            mode_state = hass.states.get(MODE_SELECT)
            mode = _clean_mode(mode_state.state if mode_state else None)
            if mode != "off":
                return
            if not hass.states.is_state(ACTIVE_INPUT_BOOLEAN, "on"):
                return
            # controleer of nog steeds geselecteerd
            sel = hass.states.get(SELECTED_CLIMATES_SENSOR)
            selected = (sel.attributes.get("entities") or []) if sel else []
            if entity_id not in selected:
                return
            applied = await _apply_off(entity_id, reason="off-override-4h")
            if applied:
                await _notify_off_restored(entity_id)

        rt.setdefault("off_override_unsub", {})[entity_id] = async_call_later(hass, OFF_OVERRIDE_HOURS * 3600, _fire)
        _LOGGER.info("ToDa off-override timer gezet voor %s (+%su)", entity_id, OFF_OVERRIDE_HOURS)

    async def _handle_climate_state_change(event):
        entity_id = event.data.get("entity_id")
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not entity_id or new_state is None or old_state is None:
            return
        if _is_suppressed(entity_id):
            return
        mode_state = hass.states.get(MODE_SELECT)
        mode = _clean_mode(mode_state.state if mode_state else None)
        if mode != "off":
            return
        if not hass.states.is_state(ACTIVE_INPUT_BOOLEAN, "on"):
            return
        sel = hass.states.get(SELECTED_CLIMATES_SENSOR)
        selected = (sel.attributes.get("entities") or []) if sel else []
        if entity_id not in selected:
            return
        # alleen reageren op echte setting-wijziging
        if _current_setting_signature(new_state) == _current_setting_signature(old_state):
            return
        # als het al de off-stand is, geen timer
        if _matches_off_target(new_state):
            _cancel_off_timer(entity_id)
            return
        _LOGGER.info("ToDa: off-override gedetecteerd op %s; timer reset (%su)", entity_id, OFF_OVERRIDE_HOURS)
        _schedule_off_restore(entity_id)

    async def _run_scheduler(_now=None, *, force: bool = False):
        # selectie per mode uit store; globale gate blijft
        if not _gate_on():
            _publish_gate("disabled")
        if not hass.states.is_state(ACTIVE_INPUT_BOOLEAN, "on"):
            _LOGGER.debug("Scheduler: tick overgeslagen (ToDa niet actief)")
            return

        stored = await store.async_load()
        if not stored:
            _LOGGER.warning("Scheduler: geen data gevonden in store")
            return

        active_key = stored.get("active_climate_schedule")
        schedules = stored.get("climate_schedules", {})
        if active_key not in schedules:
            _LOGGER.warning("Scheduler: geen actieve schedule (%s) gevonden", active_key)
            return

        root = schedules[active_key]
        mode_state = hass.states.get(MODE_SELECT)
        mode = _clean_mode(mode_state.state if mode_state else None) or _runtime_mode_from_store(stored)
        if not mode:
            return

        # force bij mode-wissel
        if mode != last_mode.get("mode"):
            force = True
            last_mode["mode"] = mode
            # mode weg van off -> timers wissen
            if mode != "off":
                _clear_all_off_timers()

        force = force or bool(rt.pop("scheduler_force", False))

        # per-mode pakketje; fallback naar legacy structuur
        mode_pkg = (root.get("modes") or {}).get(mode)
        if isinstance(mode_pkg, dict):
            climates = mode_pkg.get("climates", {})
            active_climates = mode_pkg.get("active_climates", {})
        else:
            climates = root.get("climates", {})
            by_mode = root.get("active_climates_by_mode", {})
            active_climates = by_mode.get(mode, {})

        if not climates or not active_climates:
            return

        # MANUAL: nooit sturen
        if mode == "manual":
            _LOGGER.debug("Scheduler: manual mode, geen writes")
            return

        now_time = _now_hhmm()
        day = _today_name()

        # OFF: éénmalig forceren (of na timer), geen bloklogica
        if mode == "off":
            for entity_id, enabled in active_climates.items():
                if not enabled:
                    continue
                sig = ("off",)  # gewenste off-stand signature
                last = rt.setdefault("last_applied", {}).get(entity_id)
                state = hass.states.get(entity_id)
                # force of als we nog nooit toegepast hebben in deze runtime; niet continu forceren
                if force or last != sig:
                    if await _apply_off(entity_id, active_map=active_climates, reason="off-mode"):
                        rt.setdefault("last_applied", {})[entity_id] = sig
                # als iemand het al in off-stand heeft gezet: markeer als toegepast
                elif state and _matches_off_target(state):
                    rt.setdefault("last_applied", {})[entity_id] = sig
            return

        # SCHEMA-MODES (incl. vacation): hold tot blokovergang / force
        _LOGGER.info("Scheduler tick %s %s (mode=%s force=%s)", day, now_time, mode, force)

        for entity_id, enabled in active_climates.items():
            if not enabled:
                continue
            climate_data = climates.get(entity_id)
            if not climate_data:
                continue
            blocks = climate_data.get("schedule", {}).get(day, [])
            if not blocks:
                continue

            active_block = None
            for block in blocks:
                if _time_in_block(now_time, block["start"], block["end"]):
                    active_block = block
                    break
            if not active_block:
                continue

            desired_temp = active_block.get("temperature")
            if desired_temp is None:
                continue

            # signature = blokidentiteit + gewenste instellingen (hold-model)
            sig = ("block", day, block.get("start"), block.get("end"), _norm(desired_temp), _norm(block.get("hvac_mode")), _norm(block.get("fan_mode")), _norm(block.get("swing_mode")), _norm(block.get("preset_mode")))
            last = rt.setdefault("last_applied", {}).get(entity_id)
            if not force and last == sig:
                continue  # handmatige override laten staan tot blokovergang/force

            state = hass.states.get(entity_id)
            if not state:
                continue

            # schrijf gewenste instellingen (temp altijd; modi alleen indien aanwezig in blok)
            # hvac_mode eerst indien opgegeven
            hvac = block.get("hvac_mode")
            if isinstance(hvac, str) and hvac:
                if state.state != hvac:
                    ok = await _async_climate_write(entity_id, service="set_hvac_mode", data={"hvac_mode": hvac}, active_map=active_climates, reason=f"mode={mode} block")
                    if not ok:
                        continue
                    state = hass.states.get(entity_id) or state

            fan = block.get("fan_mode")
            if isinstance(fan, str) and fan and (state.attributes or {}).get("fan_mode") != fan:
                await _async_climate_write(entity_id, service="set_fan_mode", data={"fan_mode": fan}, active_map=active_climates, reason=f"mode={mode} block")

            swing = block.get("swing_mode")
            if isinstance(swing, str) and swing and (state.attributes or {}).get("swing_mode") != swing:
                await _async_climate_write(entity_id, service="set_swing_mode", data={"swing_mode": swing}, active_map=active_climates, reason=f"mode={mode} block")

            # temperature
            current = (state.attributes or {}).get("temperature")
            if current != desired_temp:
                _LOGGER.info("Scheduler: %s -> %s (was %s) mode=%s", entity_id, desired_temp, current, mode)
                ok = await _async_climate_write(entity_id, service="set_temperature", data={"temperature": desired_temp}, active_map=active_climates, reason=f"mode={mode} block")
                if not ok:
                    continue
            rt.setdefault("last_applied", {})[entity_id] = sig

    async def _schedule_next_tick(_now=None):
        await _run_scheduler()
        async_call_later(hass, 900, _schedule_next_tick)

    # exposeer voor HEO-gate listener (directe her-run bij gate-wijziging) en force-runs
    async def _run_now(force: bool = False):
        if force:
            rt["scheduler_force"] = True
        await _run_scheduler(force=force)

    hass.data.setdefault(DOMAIN, {})["run_scheduler_now"] = _run_now
    hass.data.setdefault(DOMAIN, {})["scheduler_runtime"] = rt
    _publish_gate("disabled" if not _gate_on() else "ready")

    # luister op climate state changes (voor off-override 4u)
    # we luisteren breed op climate domain via template? niet mogelijk; luister op alle bekende climates uit store
    # fallback: luister op SELECTED_CLIMATES_SENSOR changes and rebind is complex; simpler: listen to all climate.* by tracking state changes of known entities
    # Build initial list from store
    stored = await store.async_load() or {}
    watched: set[str] = set()
    for sch in (stored.get("climate_schedules") or {}).values():
        if not isinstance(sch, dict):
            continue
        for pkg in (sch.get("modes") or {}).values():
            if isinstance(pkg, dict):
                for ent in (pkg.get("climates") or {}).keys():
                    if isinstance(ent, str):
                        watched.add(ent)
        for ent in (sch.get("climates") or {}).keys():
            if isinstance(ent, str):
                watched.add(ent)
    if watched:
        async_track_state_change_event(hass, list(watched), _handle_climate_state_change)

    # bij toda_actief toggle: force run
    async def _handle_active_toggle(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state:
            return
        if old_state.state != "on" and new_state.state == "on":
            await _run_now(force=True)

    async_track_state_change_event(hass, [ACTIVE_INPUT_BOOLEAN], _handle_active_toggle)

    # bij runtime mode change: force run (ook als iemand via UI/HBO select_option doet)
    async def _handle_mode_change(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state:
            return
        if new_state.state != old_state.state:
            await _run_now(force=True)

    async_track_state_change_event(hass, [MODE_SELECT], _handle_mode_change)

    delay = _seconds_to_next_quarter()
    _LOGGER.info("Scheduler start over %s seconden (volgend kwartier)", delay)
    async_call_later(hass, delay, _schedule_next_tick)

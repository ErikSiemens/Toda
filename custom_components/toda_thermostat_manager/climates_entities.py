from __future__ import annotations

import logging
from copy import deepcopy

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SENSOR = "sensor.toda_copy_entities_dialog"


def _get_state(hass: HomeAssistant) -> dict:
    st = hass.states.get(SENSOR)
    if not st:
        return {
            "open": False,
            "source_day": None,
            "source_climate": None,
            "target_days": [],
            "target_entities": [],
            "available_entities": [],
        }
    a = st.attributes or {}
    return {
        "open": bool(a.get("open", False)),
        "source_day": a.get("source_day"),
        "source_climate": a.get("source_climate"),
        "target_days": list(a.get("target_days") or []),
        "target_entities": list(a.get("target_entities") or []),
        "available_entities": list(a.get("available_entities") or []),
    }


def _publish(hass: HomeAssistant, state: dict) -> None:
    open_flag = bool(state.get("open"))
    attrs = {
        "open": open_flag,
        "source_day": state.get("source_day"),
        "source_climate": state.get("source_climate"),
        "target_days": [d for d in (state.get("target_days") or []) if d in DAYS],
        "target_entities": list(state.get("target_entities") or []),
        "available_entities": list(state.get("available_entities") or []),
    }
    hass.states.async_set(SENSOR, "open" if open_flag else "closed", attrs)


def _active_climates_for_schedule(hass: HomeAssistant, schedule: dict) -> list[str]:
    """Actieve climates voor de huidige (bewerk/runtime) schedule-mode."""
    mapping = schedule.get("active_climates") or {}
    if not mapping:
        # legacy fallback
        by_mode = schedule.get("active_climates_by_mode", {}) or {}
        mode_state = hass.states.get("input_select.toda_schedule_modes")
        mode = mode_state.state if mode_state else None
        if mode in ("unknown", "unavailable", "", "➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate", "Choose"):
            mode = None
        mapping = by_mode.get(mode, {}) if mode else {}
    out: list[str] = []
    seen: set[str] = set()
    for climate in (schedule.get("climates") or {}).keys():
        if mapping.get(climate) and climate not in seen:
            seen.add(climate)
            out.append(climate)
    for climate, enabled in (mapping or {}).items():
        if enabled and isinstance(climate, str) and climate not in seen:
            seen.add(climate)
            out.append(climate)
    return out


def _capabilities_for(hass: HomeAssistant, cdata: dict | None, climate: str) -> dict:
    caps = ((cdata or {}).get("states") or {}).get("capabilities") or {}
    if caps:
        return caps
    # fallback live state
    st = hass.states.get(climate)
    attrs = (st.attributes or {}) if st else {}
    out: dict[str, dict] = {}
    for attr, value in attrs.items():
        if attr.endswith("_modes") and isinstance(value, list):
            out[attr[:-6]] = {"type": "enum", "options": value}
        if attr.startswith("min_"):
            base = attr[4:]
            max_key = f"max_{base}"
            if max_key in attrs:
                out[base] = {"type": "number", "min": attrs.get(attr), "max": attrs.get(max_key)}
    return out


def _filter_states_for_target(source_states: dict | None, caps: dict) -> dict:
    """Neem alleen states over die doel-entiteit ondersteunt."""
    src = source_states or {}
    if not caps:
        # geen capabilities bekend: neem niets speciaals over (veiligst)
        return {}
    out: dict = {}
    for key, value in src.items():
        if not isinstance(key, str):
            continue
        # enum modes: hvac_mode -> capability 'hvac'
        if key.endswith("_mode"):
            base = key[:-5]  # hvac_mode -> hvac
            cap = caps.get(base)
            if isinstance(cap, dict) and cap.get("type") == "enum":
                options = cap.get("options") or []
                if value in options:
                    out[key] = value
            continue
        # direct enum key match (zelden)
        cap = caps.get(key)
        if isinstance(cap, dict) and cap.get("type") == "enum":
            options = cap.get("options") or []
            if value in options:
                out[key] = value
        # number states laten we bewust niet blind kopiëren (temp wordt apart afgehandeld)
    return out


def _adapt_blocks_for_target(source_blocks: list[dict], target_cdata: dict | None, target_climate: str, hass: HomeAssistant) -> list[dict]:
    caps = _capabilities_for(hass, target_cdata, target_climate)
    temp_cap = caps.get("temp") if isinstance(caps.get("temp"), dict) else {}
    tmin = temp_cap.get("min")
    tmax = temp_cap.get("max")
    adapted: list[dict] = []
    for b in source_blocks or []:
        nb = {
            "start": b.get("start"),
            "end": b.get("end"),
        }
        temp = b.get("temperature", 16)
        try:
            temp = float(temp)
        except Exception:
            temp = 16.0
        if isinstance(tmin, (int, float)):
            temp = max(float(tmin), temp)
        if isinstance(tmax, (int, float)):
            temp = min(float(tmax), temp)
        # behoud int waar mogelijk
        nb["temperature"] = int(temp) if float(temp).is_integer() else temp
        states = _filter_states_for_target(b.get("states") or {}, caps)
        if states:
            nb["states"] = states
        adapted.append(nb)
    return adapted


def register_services(
    hass: HomeAssistant,
    data: dict,
    ui: dict,
    get_schedule,
    mark_dirty,
    flush_store,
    build_editor_model,
    publish_editor_sensors,
    update_selected_climate_sensor,
) -> None:
    """Kopieer bron-dag naar (entiteiten x dagen) in scheduledt-buffer."""

    def _ensure_closed():
        if hass.states.get(SENSOR) is None:
            _publish(hass, {
                "open": False,
                "source_day": None,
                "source_climate": None,
                "target_days": [],
                "target_entities": [],
                "available_entities": [],
            })

    _ensure_closed()

    def _default_targets(climate: str, day: str) -> dict:
        schedule = get_schedule()
        active = _active_climates_for_schedule(hass, schedule)
        # default: bron geselecteerd
        return {
            "open": True,
            "source_day": day,
            "source_climate": climate,
            "target_days": [day] if day in DAYS else [],
            "target_entities": [climate] if climate else ([active[0]] if active else []),
            "available_entities": active,
        }

    async def copy_entities_dialog_open(call: ServiceCall):
        climate = ui.get("selected_climate_weekvw") or ui.get("selected_climate_editor")
        day = ui.get("selected_day")
        schedule = get_schedule()
        active = _active_climates_for_schedule(hass, schedule)
        # Toon weekoverzicht erbij (schedule-editor blijft open)
        hass.states.async_set("sensor.toda_view_mode", "both", {})
        if not climate or not day:
            _LOGGER.warning("COPY ENTITIES OPEN: missing climate/day (climate=%s day=%s)", climate, day)
            _publish(hass, {
                "open": True,
                "source_day": day,
                "source_climate": climate,
                "target_days": [day] if day in DAYS else [],
                "target_entities": [climate] if climate else [],
                "available_entities": active,
            })
            return
        _publish(hass, _default_targets(climate, day))

    async def copy_entities_dialog_toggle_day(call: ServiceCall):
        day = call.data.get("day")
        if day not in DAYS:
            return
        st = _get_state(hass)
        if not st.get("open"):
            return
        source = st.get("source_day")
        targets = list(st.get("target_days") or [])
        if day in targets:
            if day == source:
                return
            targets = [d for d in targets if d != day]
        else:
            targets.append(day)
        st["target_days"] = [d for d in DAYS if d in set(targets)]
        _publish(hass, st)

    async def copy_entities_dialog_toggle_entity(call: ServiceCall):
        st = _get_state(hass)
        if not st.get("open"):
            return
        entity = call.data.get("entity_id") or call.data.get("entity")
        # support index from fixed dashboard slots (button-card doesn't template service_data reliably)
        if (not entity or not isinstance(entity, str)) and "index" in call.data:
            try:
                idx = int(call.data.get("index"))
            except Exception:
                idx = -1
            avail = list(st.get("available_entities") or [])
            if 0 <= idx < len(avail):
                entity = avail[idx]
        if not entity or not isinstance(entity, str):
            return
        source = st.get("source_climate")
        targets = list(st.get("target_entities") or [])
        if entity in targets:
            if entity == source:
                return
            targets = [e for e in targets if e != entity]
        else:
            targets.append(entity)
        st["target_entities"] = targets
        _publish(hass, st)

    async def copy_entities_dialog_close(call: ServiceCall):
        st = _get_state(hass)
        st["open"] = False
        _publish(hass, st)

    async def copy_entities_dialog_save(call: ServiceCall):
        st = _get_state(hass)
        climate = call.data.get("climate") or st.get("source_climate") or ui.get("selected_climate_weekvw")
        source_day = call.data.get("source_day") or st.get("source_day") or ui.get("selected_day")
        target_days = call.data.get("target_days") or st.get("target_days") or []
        target_entities = call.data.get("target_entities") or st.get("target_entities") or []
        if isinstance(target_days, str):
            target_days = [target_days]
        if isinstance(target_entities, str):
            target_entities = [target_entities]
        target_days = [d for d in target_days if d in DAYS]
        target_entities = [e for e in target_entities if isinstance(e, str)]

        if not climate or not source_day:
            _publish(hass, {**st, "open": False})
            return
        if source_day not in DAYS or not target_days or not target_entities:
            _publish(hass, {**st, "open": False})
            return

        schedule = get_schedule()
        store_source = schedule["climates"].get(climate)
        if not store_source:
            _publish(hass, {**st, "open": False})
            return

        scheduledt = hass.data.get(DOMAIN, {}).get("scheduledt")
        if scheduledt is not None:
            scheduledt.ensure(climate, store_source)
            source_cdata = scheduledt.get_climate_data(climate) or store_source
        else:
            source_cdata = store_source

        source_blocks = ((source_cdata or {}).get("schedule") or {}).get(source_day)
        if source_blocks is None:
            _LOGGER.warning("COPY ENTITIES SAVE: no blocks for %s/%s", climate, source_day)
            _publish(hass, {**st, "open": False})
            return

        # Zorg dat alle doel-climates in scheduledt-werkkopie zitten (geen store-mutatie).
        if scheduledt is None:
            _LOGGER.warning("COPY ENTITIES SAVE: scheduledt unavailable")
            _publish(hass, {**st, "open": False})
            return
        if not scheduledt.active:
            scheduledt.open(climate, store_source)
        else:
            scheduledt.ensure(climate, store_source)
        # bron kan inmiddels in working zitten
        source_cdata = scheduledt.get_climate_data(climate) or source_cdata
        source_blocks = ((source_cdata or {}).get("schedule") or {}).get(source_day)
        if source_blocks is None:
            _LOGGER.warning("COPY ENTITIES SAVE: no blocks for %s/%s", climate, source_day)
            _publish(hass, {**st, "open": False})
            return

        changed_any = False
        for target_climate in target_entities:
            target_store = schedule["climates"].get(target_climate)
            if not target_store:
                continue
            scheduledt.ensure_climate(target_climate, target_store)
            target_cdata = scheduledt.get_climate_data(target_climate)
            if not target_cdata:
                continue

            for day in target_days:
                adapted = _adapt_blocks_for_target(source_blocks, target_cdata, target_climate, hass)
                target_cdata.setdefault("schedule", {})[day] = deepcopy(adapted)
                changed_any = True

        if changed_any and scheduledt is not None:
            scheduledt.dirty = True
            scheduledt._push_live()
        elif changed_any:
            mark_dirty()

        # refresh editor view als huidige climate/dag geraakt is
        current_day = ui.get("selected_day")
        current_climate = ui.get("selected_climate_weekvw") or ui.get("selected_climate_editor")
        if current_climate and current_day:
            cur_cdata = scheduledt.get_climate_data(current_climate) if scheduledt else None
            if cur_cdata is None:
                cur_cdata = schedule["climates"].get(current_climate)
            if cur_cdata:
                blocks = (cur_cdata.get("schedule") or {}).get(current_day)
                if blocks is not None:
                    raw = {
                        "climate": current_climate,
                        "day": current_day,
                        "blocks": deepcopy(blocks),
                        "states": cur_cdata.get("states"),
                        "config": cur_cdata.get("config"),
                    }
                    editor_model = build_editor_model(raw, hass)
                    if editor_model:
                        await publish_editor_sensors(hass, editor_model)

        # GEEN refresh Slimme Heating hier: pas bij scheduledt_save
        _LOGGER.warning("COPY ENTITIES SAVE: %s %s -> entities=%s days=%s", climate, source_day, target_entities, target_days)
        _publish(hass, {
            "open": False,
            "source_day": source_day,
            "source_climate": climate,
            "target_days": list(target_days),
            "target_entities": list(target_entities),
        })


    hass.services.async_register(DOMAIN, "copy_entities_dialog_open", copy_entities_dialog_open)
    hass.services.async_register(DOMAIN, "copy_entities_dialog_toggle_day", copy_entities_dialog_toggle_day)
    hass.services.async_register(DOMAIN, "copy_entities_dialog_toggle_entity", copy_entities_dialog_toggle_entity)
    hass.services.async_register(DOMAIN, "copy_entities_dialog_close", copy_entities_dialog_close)
    hass.services.async_register(DOMAIN, "copy_entities_dialog_save", copy_entities_dialog_save)

    _LOGGER.warning("CLIMATES_ENTITIES services registered")

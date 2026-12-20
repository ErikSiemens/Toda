from __future__ import annotations

import logging
from copy import deepcopy

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SENSOR = "sensor.toda_copy_dialog"


def _get_state(hass: HomeAssistant) -> dict:
    st = hass.states.get(SENSOR)
    if not st:
        return {"open": False, "source_day": None, "source_climate": None, "target_days": []}
    a = st.attributes or {}
    return {
        "open": bool(a.get("open", False)),
        "source_day": a.get("source_day"),
        "source_climate": a.get("source_climate"),
        "target_days": list(a.get("target_days") or []),
    }


def _publish(hass: HomeAssistant, state: dict) -> None:
    open_flag = bool(state.get("open"))
    attrs = {
        "open": open_flag,
        "source_day": state.get("source_day"),
        "source_climate": state.get("source_climate"),
        "target_days": list(state.get("target_days") or []),
    }
    hass.states.async_set(SENSOR, "open" if open_flag else "closed", attrs)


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
    """Registreer copy-days services. Engelse dagsleutels: monday..sunday."""

    def _ensure_closed():
        if hass.states.get(SENSOR) is None:
            _publish(hass, {"open": False, "source_day": None, "source_climate": None, "target_days": []})

    _ensure_closed()

    async def copy_day_dialog_open(call: ServiceCall):
        climate = ui.get("selected_climate_weekvw") or ui.get("selected_climate_editor")
        day = ui.get("selected_day")
        # Toon weekoverzicht erbij (schedule-editor blijft open)
        hass.states.async_set("sensor.toda_view_mode", "both", {})
        if not climate or not day:
            _LOGGER.warning("COPY DAYS OPEN: missing climate/day (climate=%s day=%s)", climate, day)
            _publish(hass, {"open": True, "source_day": day, "source_climate": climate, "target_days": [day] if day else []})
            return
        _publish(hass, {
            "open": True,
            "source_day": day,
            "source_climate": climate,
            "target_days": [day],  # bron-dag alvast aangekruist
        })

    async def copy_day_dialog_toggle(call: ServiceCall):
        day = call.data.get("day")
        if day not in DAYS:
            _LOGGER.warning("COPY DAYS TOGGLE: invalid day %s", day)
            return
        st = _get_state(hass)
        if not st.get("open"):
            return
        source = st.get("source_day")
        targets = list(st.get("target_days") or [])
        if day in targets:
            # bron-dag blijft aan
            if day == source:
                return
            targets = [d for d in targets if d != day]
        else:
            targets.append(day)
        # behoud DAYS-volgorde
        targets = [d for d in DAYS if d in set(targets)]
        st["target_days"] = targets
        _publish(hass, st)

    async def copy_day_dialog_close(call: ServiceCall):
        st = _get_state(hass)
        st["open"] = False
        _publish(hass, st)

    async def copy_day_dialog_save(call: ServiceCall):
        st = _get_state(hass)
        climate = call.data.get("climate") or st.get("source_climate") or ui.get("selected_climate_weekvw")
        source_day = call.data.get("source_day") or st.get("source_day") or ui.get("selected_day")
        target_days = call.data.get("target_days") or st.get("target_days") or []
        if isinstance(target_days, str):
            target_days = [target_days]
        target_days = [d for d in target_days if d in DAYS]

        if not climate or not source_day:
            _LOGGER.warning("COPY DAYS SAVE: missing climate/source_day")
            _publish(hass, {**st, "open": False})
            return
        if source_day not in DAYS:
            _LOGGER.warning("COPY DAYS SAVE: invalid source_day %s", source_day)
            _publish(hass, {**st, "open": False})
            return
        if not target_days:
            _LOGGER.warning("COPY DAYS SAVE: no target_days selected")
            _publish(hass, {**st, "open": False})
            return

        schedule = get_schedule()
        store_cdata = schedule["climates"].get(climate)
        if not store_cdata:
            _LOGGER.warning("COPY DAYS SAVE: unknown climate %s", climate)
            _publish(hass, {**st, "open": False})
            return

        # Werk in scheduledt-werkkopie (geen store commit)
        scheduledt = hass.data.get(DOMAIN, {}).get("scheduledt")
        if scheduledt is not None:
            scheduledt.ensure(climate, store_cdata)
            cdata = scheduledt.get_climate_data(climate)
        else:
            cdata = store_cdata

        source_blocks = ((cdata or {}).get("schedule") or {}).get(source_day)
        if source_blocks is None:
            _LOGGER.warning("COPY DAYS SAVE: no blocks for %s/%s", climate, source_day)
            _publish(hass, {**st, "open": False})
            return

        for day in target_days:
            if day == source_day:
                continue
            cdata.setdefault("schedule", {})[day] = deepcopy(source_blocks)
        # markeer buffer dirty (geen flush naar store)
        if scheduledt is not None:
            scheduledt.dirty = True
            scheduledt._push_live()

        # refresh editor view als de huidige dag is overschreven
        current_day = ui.get("selected_day")
        if current_day in target_days or current_day == source_day:
            blocks = cdata.get("schedule", {}).get(current_day) or deepcopy(source_blocks)
            raw = {
                "climate": climate,
                "day": current_day,
                "blocks": deepcopy(blocks),
                "states": cdata.get("states"),
                "config": cdata.get("config"),
            }
            editor_model = build_editor_model(raw, hass)
            if editor_model:
                await publish_editor_sensors(hass, editor_model)

# refresh Slimme Heating alleen bij scheduledt_save/close (niet bij kopie->buffer)

        _LOGGER.warning("COPY DAYS SAVE: %s %s -> %s", climate, source_day, target_days)
        _publish(hass, {
            "open": False,
            "source_day": source_day,
            "source_climate": climate,
            "target_days": list(target_days),
        })

    hass.services.async_register(DOMAIN, "copy_day_dialog_open", copy_day_dialog_open)
    hass.services.async_register(DOMAIN, "copy_day_dialog_toggle", copy_day_dialog_toggle)
    hass.services.async_register(DOMAIN, "copy_day_dialog_close", copy_day_dialog_close)
    hass.services.async_register(DOMAIN, "copy_day_dialog_save", copy_day_dialog_save)

    _LOGGER.warning("CLIMATES_DAYS services registered")

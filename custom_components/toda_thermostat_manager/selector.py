from __future__ import annotations

from typing import Callable
from copy import deepcopy

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN


def _snapshot_climate_states(hass: HomeAssistant, climate_entity: str, previous: dict | None = None) -> dict:
    state = hass.states.get(climate_entity)
    if not state:
        return previous or {}

    attrs = dict(state.attributes)
    previous = previous or {}

    prev_initial = previous.get("initial", {})
    prev_backup = previous.get("backup", {})

    capabilities: dict[str, dict] = {}

    for attr, value in attrs.items():
        if attr.endswith("_modes") and isinstance(value, list):
            key = attr[:-6]
            capabilities[key] = {
                "type": "enum",
                "options": value,
            }

        if attr.startswith("min_"):
            base = attr[4:]
            max_key = f"max_{base}"
            if max_key in attrs:
                capabilities[base] = {
                    "type": "number",
                    "min": attrs.get(attr),
                    "max": attrs.get(max_key),
                    "step": attrs.get("target_temp_step"),
                }

    initial: dict[str, object] = {}
    backup: dict[str, object] = dict(prev_backup)

    for key in capabilities:
        if key in attrs:
            value = attrs.get(key)
            if value is None and key in backup:
                value = backup.pop(key)
            initial[key] = value

    for key, old_value in prev_initial.items():
        if key in capabilities:
            continue
        if old_value is not None:
            backup[key] = old_value

    return {
        "state": state.state,
        "attributes": attrs,
        "capabilities": capabilities,
        "initial": initial,
        "backup": backup,
    }


def register_selector_services(
    hass: HomeAssistant,
    data: dict,
    ui: dict,
    get_schedule: Callable,
    mark_dirty: Callable,
    update_selected_sensor: Callable,
):
    """
    Registreert ALLE Card selector (selector) services.
    selectorcrd:
    - selecteert actieve climate entiteiten per schedule mode
    - mag NIET schedules aanpassen
    - mag NIET states ophalen
    """

    ACTION_OPTIONS = {"➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate", "Choose"}

    def _current_mode() -> str | None:
        ui = data.get("ui", {})
        if ui.get("bewerkmodus"):
            m = ui.get("edit_mode")
            if m and m not in ACTION_OPTIONS and m not in ("unknown", "unavailable"):
                return m
        state = hass.states.get("input_select.toda_schedule_modes")
        if not state:
            return None
        mode = state.state
        if not mode or mode in ACTION_OPTIONS or mode in ("unknown", "unavailable"):
            return None
        return mode

    def _mode_map(schedule: dict, mode: str) -> dict:
        # nieuw model: active_climates op pakketje; legacy fallback
        if "active_climates" in schedule:
            return schedule.setdefault("active_climates", {})
        by_mode = schedule.setdefault("active_climates_by_mode", {})
        return by_mode.setdefault(mode, {})

    async def service_add_climate(call: ServiceCall):
        climate = call.data.get("entity_id")
        if not climate:
            return

        schedule = get_schedule()
        mode = _current_mode()
        if not mode:
            return

        if climate not in schedule["climates"]:
            schedule["climates"][climate] = {
                "schedule": {
                    "monday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "tuesday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "wednesday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "thursday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "friday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "saturday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                    "sunday": [{"start": "00:00", "end": "24:00", "temperature": 12}],
                },
                "states": None,
                "config": {},
            }

            snap = _snapshot_climate_states(hass, climate)
            if snap:
                schedule["climates"][climate]["states"] = snap

        active = _mode_map(schedule, mode)
        active[climate] = True

        if callable(mark_dirty):
            mark_dirty()
        if callable(update_selected_sensor):
            await update_selected_sensor()

    async def service_remove_climate(call: ServiceCall):
        climate = call.data.get("entity_id")
        if not climate:
            return

        schedule = get_schedule()
        mode = _current_mode()
        if not mode:
            return

        active = _mode_map(schedule, mode)
        active.pop(climate, None)

        if ui.get("selected_climate_weekcrd") == climate:
            ui["selected_climate_weekcrd"] = None
        if ui.get("selected_climate_editor") == climate:
            ui["selected_climate_editor"] = None

        if callable(mark_dirty):
            mark_dirty()
        if callable(update_selected_sensor):
            await update_selected_sensor()

    async def service_toggle_climate_active(call: ServiceCall):
        climate = call.data.get("entity_id")
        if not climate:
            return

        schedule = get_schedule()
        mode = _current_mode()
        if not mode:
            return

        if climate not in schedule.get("climates", {}):
            return

        active = _mode_map(schedule, mode)
        active[climate] = not active.get(climate, False)

        if callable(mark_dirty):
            mark_dirty()
        if callable(update_selected_sensor):
            await update_selected_sensor()

    hass.services.async_register(DOMAIN, "add_climate", service_add_climate)
    hass.services.async_register(DOMAIN, "remove_climate", service_remove_climate)
    hass.services.async_register(DOMAIN, "toggle_climate_active", service_toggle_climate_active)

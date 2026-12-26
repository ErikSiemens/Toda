from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
):
    async_add_entities(
        [TodaSelectedClimatesSensor(hass, entry)],
        update_before_add=True,
    )


class TodaSelectedClimatesSensor(SensorEntity):
    _attr_name = "ToDa Selected Climates"
    _attr_unique_id = "toda_selected_climates"
    _attr_icon = "mdi:thermostat"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry

    def _data(self):
        return self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})

    def _current_mode(self) -> str | None:
        data = self._data()
        ui = data.get("ui", {})
        action = {"➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate", "Choose", "unknown", "unavailable", ""}
        if ui.get("bewerkmodus"):
            m = ui.get("edit_mode")
            if m and m not in action:
                return m
        state = self.hass.states.get("input_select.toda_schedule_modes")
        if not state:
            return None
        mode = state.state
        if mode in action:
            return None
        return mode

    def _entities_for_mode(self) -> list[str]:
        data = self._data()
        schedules = data.get("climate_schedules", {})
        active_key = data.get("active_climate_schedule")
        root = schedules.get(active_key, {})
        mode = self._current_mode()
        if not mode:
            return []
        pkg = (root.get("modes") or {}).get(mode, {})
        mapping = pkg.get("active_climates") or {}
        if not mapping:
            by_mode = root.get("active_climates_by_mode", {})
            mapping = by_mode.get(mode, {}) or {}
        return [entity_id for entity_id, enabled in mapping.items() if enabled]

    @property
    def native_value(self):
        return len(self._entities_for_mode())

    @property
    def extra_state_attributes(self):
        data = self._data()
        ui = data.get("ui", {})
        root = (data.get("climate_schedules", {}) or {}).get(data.get("active_climate_schedule"), {})
        return {
            "entities": self._entities_for_mode(),
            "mode": self._current_mode(),
            "runtime_mode": root.get("active_runtime_mode"),
            "bewerkmodus": bool(ui.get("bewerkmodus")),
            "heo_koppeling": bool(ui.get("heo_koppeling")),
            "heo_gate": bool(ui.get("heo_gate")),
            "heo_gate_entity": ui.get("heo_gate_entity") or "binary_sensor.heo_write_allowed",
        }

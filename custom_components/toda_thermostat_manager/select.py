from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

LIVE_SENSOR = "sensor.toda_blockdt_live"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    entities = [TodaEditModeSelect(hass, entry)]

    state = hass.states.get(LIVE_SENSOR)
    if state:
        attr = state.attributes or {}
        modes = attr.get("modes", {})
        for key in modes.keys():
            entities.append(TodaDynamicMode(hass, key))

    async_add_entities(entities, True)


class TodaEditModeSelect(SelectEntity):
    _attr_name = "ToDa Edit Schedule Mode"
    _attr_unique_id = "toda_bewerk_schedule_mode"
    _attr_icon = "mdi:calendar-edit"
    _attr_should_poll = True

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry
        self._attr_options = []
        self._attr_current_option = None

    def _data(self):
        return self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})

    async def async_update(self):
        data = self._data()
        modes = data.get("schedule_modes", []) or []
        action = {"➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate", "Choose"}
        self._attr_options = [m for m in modes if m not in action]
        ui = data.get("ui", {})
        cur = ui.get("edit_mode")
        if cur not in self._attr_options:
            st = self.hass.states.get("input_select.toda_schedule_modes")
            rm = st.state if st and st.state in self._attr_options else None
            cur = rm or (self._attr_options[0] if self._attr_options else None)
            ui["edit_mode"] = cur
        self._attr_current_option = cur

    async def async_select_option(self, option: str) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_edit_mode", {"mode": option}, blocking=False
        )
        self._attr_current_option = option
        self.async_write_ha_state()


class TodaDynamicMode(SelectEntity):

    def __init__(self, hass, key):

        self.hass = hass
        self.key = key

        self._attr_name = f"Toda BlockDT {key}"
        self._attr_unique_id = f"toda_blockdt_{key}"

        self._options = []
        self._value = None

    async def async_added_to_hass(self):

        async_track_state_change_event(
            self.hass,
            LIVE_SENSOR,
            self._sensor_updated,
        )

        await self._update()

    async def _sensor_updated(self, event):

        await self._update()
        self.async_write_ha_state()

    async def _update(self):

        state = self.hass.states.get(LIVE_SENSOR)

        if not state:
            return

        attr = state.attributes or {}

        modes = attr.get("modes", {})

        mode = modes.get(self.key, {})

        self._options = mode.get("options", [])
        self._value = mode.get("current")

    @property
    def options(self):
        return self._options

    @property
    def current_option(self):
        return self._value

    async def async_select_option(self, option):

        state = self.hass.states.get(LIVE_SENSOR)

        if not state:
            return

        attr = dict(state.attributes)

        modes = dict(attr.get("modes", {}))
        mode = dict(modes.get(self.key, {}))

        mode["current"] = option
        modes[self.key] = mode

        attr["modes"] = modes
        attr["dirty"] = True

        self.hass.states.async_set(
            LIVE_SENSOR,
            "active",
            attr,
        )

        self._value = option
        self.async_write_ha_state()
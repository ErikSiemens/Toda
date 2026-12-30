from __future__ import annotations

import logging
from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

LIVE_SENSOR = "sensor.toda_blockdt_live"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):

    async_add_entities([
        TodaBlockStartTime(hass),
        TodaBlockEndTime(hass),
    ], True)


class BaseBlockTime(TimeEntity):

    def __init__(self, hass, key):
        self.hass = hass
        self.key = key
        self._value = None

    def _get_blockdt(self):
        data = self.hass.data.get(DOMAIN, {})
        blockdt = data.get("blockdt")
        if blockdt:
            return blockdt
        for value in data.values():
            if isinstance(value, dict) and value.get("blockdt"):
                return value["blockdt"]
        return None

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
        block = attr.get("block") or {}

        value = block.get(self.key)

        if not value:
            return

        # 24:00 fix
        if value == "24:00":
            value = "23:59"

        try:
            h, m = value.split(":")
            self._value = time(int(h), int(m))
        except Exception as e:
            _LOGGER.error("BLOCKDT TIME parse error %s", e)

    @property
    def native_value(self):
        return self._value

    async def async_set_value(self, value: time):
        """User changed start/end time"""
        blockdt = self._get_blockdt()
        if not blockdt or not blockdt.active or not blockdt.block:
            _LOGGER.error("BLOCKDT TIME: cannot write, blockdt RAM not active")
            return

        formatted = value.strftime("%H:%M")
        blockdt.block[self.key] = formatted
        blockdt.dirty = True
        blockdt._push_live()

        self._value = value
        self.async_write_ha_state()


class TodaBlockStartTime(BaseBlockTime):

    _attr_name = "Toda BlockDT Start"
    _attr_unique_id = "toda_blockdt_start"

    def __init__(self, hass):
        super().__init__(hass, "start")


class TodaBlockEndTime(BaseBlockTime):

    _attr_name = "Toda BlockDT End"
    _attr_unique_id = "toda_blockdt_end"

    def __init__(self, hass):
        super().__init__(hass, "end")
from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

LIVE_SENSOR = "sensor.toda_blockdt_live"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    """Setup Number entity"""
    _LOGGER.error("BLOCKDT NUMBER: async_setup_entry START")

    entity = TodaBlockTemperatureNumber(hass)

    async_add_entities([entity])

    _LOGGER.error("BLOCKDT NUMBER: entity registered")


class TodaBlockTemperatureNumber(NumberEntity):
    """Temperature editor for BlockDT"""

    _attr_name = "Toda BlockDT Temperature"
    _attr_unique_id = "toda_blockdt_temperature"

    def __init__(self, hass: HomeAssistant):
        _LOGGER.error("BLOCKDT NUMBER: __init__")

        self.hass = hass
        self._value = None
        self._min = 5
        self._max = 35
        self._step = 1

    async def async_added_to_hass(self):
        """Called when entity is added to HA"""
        _LOGGER.error("BLOCKDT NUMBER: async_added_to_hass")

        async_track_state_change_event(
            self.hass,
            LIVE_SENSOR,
            self._live_updated,
        )

        await self._update_from_live()

    async def _live_updated(self, event):
        """Triggered when live sensor changes"""
        _LOGGER.error("BLOCKDT NUMBER: LIVE SENSOR UPDATE")

        await self._update_from_live()
        self.async_write_ha_state()

    async def _update_from_live(self):
        """Read values from sensor.toda_blockdt_live"""
        _LOGGER.error("BLOCKDT NUMBER: reading live sensor")

        state = self.hass.states.get(LIVE_SENSOR)

        if not state:
            _LOGGER.error("BLOCKDT NUMBER: live sensor NOT FOUND")
            return

        attr = state.attributes or {}

        block = attr.get("block") or {}
        meta = attr.get("meta") or {}

        _LOGGER.error("BLOCKDT NUMBER: attributes read")

        self._value = block.get("temperature")

        self._min = meta.get("min_temp", 5)
        self._max = meta.get("max_temp", 35)
        self._step = meta.get("step", 1)

        _LOGGER.error(
            "BLOCKDT NUMBER: values temp=%s min=%s max=%s step=%s",
            self._value,
            self._min,
            self._max,
            self._step,
        )

    @property
    def native_value(self):
        return self._value

    @property
    def native_min_value(self):
        return self._min

    @property
    def native_max_value(self):
        return self._max

    @property
    def native_step(self):
        return self._step

    def _get_blockdt(self):
        data = self.hass.data.get(DOMAIN, {})
        blockdt = data.get("blockdt")
        if blockdt:
            return blockdt
        for value in data.values():
            if isinstance(value, dict) and value.get("blockdt"):
                return value["blockdt"]
        return None

    async def async_set_native_value(self, value: float):
        """User changed slider"""
        _LOGGER.error("BLOCKDT NUMBER: USER SET TEMPERATURE %s", value)

        blockdt = self._get_blockdt()
        if not blockdt or not blockdt.active or not blockdt.block:
            _LOGGER.error("BLOCKDT NUMBER: cannot write, blockdt RAM not active")
            return

        blockdt.block["temperature"] = float(value)
        blockdt.dirty = True

        _LOGGER.error("BLOCKDT NUMBER: writing updated temperature to RAM")
        blockdt._push_live()

        self._value = float(value)
        self.async_write_ha_state()
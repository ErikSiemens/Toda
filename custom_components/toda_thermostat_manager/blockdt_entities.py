from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity
from homeassistant.components.time import TimeEntity
from homeassistant.helpers.entity import Entity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


# -------------------------------------------------
# TEMPERATURE ENTITY
# -------------------------------------------------
class TodaBlockTemperatureNumber(NumberEntity):
    """Editor temperature slider"""

    _attr_name = "Block Temperature"
    _attr_unique_id = "toda_block_temperature"
    _attr_native_min_value = 5
    _attr_native_max_value = 35
    _attr_native_step = 0.5

    def __init__(self, hass, blockdt):
        self.hass = hass
        self.blockdt = blockdt
        self._attr_native_value = None

    @property
    def native_value(self):
        if not self.blockdt.block:
            return None
        return self.blockdt.block.get("temperature")

    async def async_set_native_value(self, value: float) -> None:
        if not self.blockdt.block:
            return

        _LOGGER.warning("BLOCKDT ENTITY temperature → %s", value)

        self.blockdt.block["temperature"] = value
        self.blockdt.dirty = True
        self.blockdt._push_live()

        self.async_write_ha_state()


# -------------------------------------------------
# START TIME ENTITY
# -------------------------------------------------
class TodaBlockStartTime(TimeEntity):
    """Editor start time"""

    _attr_name = "Block Start"
    _attr_unique_id = "toda_block_start"

    def __init__(self, hass, blockdt):
        self.hass = hass
        self.blockdt = blockdt

    @property
    def native_value(self):
        if not self.blockdt.block:
            return None

        import datetime

        start = self.blockdt.block.get("start")
        if not start:
            return None

        h, m = start.split(":")
        return datetime.time(int(h), int(m))

    async def async_set_value(self, value):
        if not self.blockdt.block:
            return

        new = value.strftime("%H:%M")

        _LOGGER.warning("BLOCKDT ENTITY start → %s", new)

        self.blockdt.block["start"] = new
        self.blockdt.dirty = True
        self.blockdt._push_live()

        self.async_write_ha_state()


# -------------------------------------------------
# END TIME ENTITY
# -------------------------------------------------
class TodaBlockEndTime(TimeEntity):
    """Editor end time"""

    _attr_name = "Block End"
    _attr_unique_id = "toda_block_end"

    def __init__(self, hass, blockdt):
        self.hass = hass
        self.blockdt = blockdt

    @property
    def native_value(self):
        if not self.blockdt.block:
            return None

        import datetime

        end = self.blockdt.block.get("end")
        if not end:
            return None

        if end == "24:00":
            return datetime.time(23, 59)

        h, m = end.split(":")
        return datetime.time(int(h), int(m))

    async def async_set_value(self, value):
        if not self.blockdt.block:
            return

        new = value.strftime("%H:%M")

        _LOGGER.warning("BLOCKDT ENTITY end → %s", new)

        self.blockdt.block["end"] = new
        self.blockdt.dirty = True
        self.blockdt._push_live()

        self.async_write_ha_state()
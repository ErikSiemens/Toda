from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
):
    async_add_entities(
        [
            TodaBewerkmodusSwitch(hass, entry),
            TodaHeoKoppelingSwitch(hass, entry),
            TodaHeoGateSwitch(hass, entry),
        ],
        True,
    )


class _BaseTodaSwitch(SwitchEntity):
    _attr_should_poll = True

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry

    def _data(self):
        return self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})

    def _ui(self):
        return self._data().get("ui", {})


class TodaBewerkmodusSwitch(_BaseTodaSwitch):
    _attr_name = "ToDa Bewerkmodus"
    _attr_unique_id = "toda_bewerkmodus"
    _attr_icon = "mdi:calendar-edit"

    @property
    def is_on(self):
        return bool(self._ui().get("bewerkmodus"))

    async def async_turn_on(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_bewerkmodus", {"enabled": True}, blocking=True
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_bewerkmodus", {"enabled": False}, blocking=True
        )
        self.async_write_ha_state()


class TodaHeoKoppelingSwitch(_BaseTodaSwitch):
    _attr_name = "ToDa HEO-koppeling"
    _attr_unique_id = "toda_heo_koppeling"
    _attr_icon = "mdi:handshake"

    @property
    def is_on(self):
        return bool(self._ui().get("heo_koppeling"))

    async def async_turn_on(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_heo_koppeling", {"enabled": True}, blocking=True
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_heo_koppeling", {"enabled": False}, blocking=True
        )
        self.async_write_ha_state()


class TodaHeoGateSwitch(_BaseTodaSwitch):
    _attr_name = "ToDa HEO gate"
    _attr_unique_id = "toda_heo_gate"
    _attr_icon = "mdi:gate"

    @property
    def is_on(self):
        return bool(self._ui().get("heo_gate"))

    async def async_turn_on(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_heo_gate", {"enabled": True}, blocking=True
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.hass.services.async_call(
            DOMAIN, "set_heo_gate", {"enabled": False}, blocking=True
        )
        self.async_write_ha_state()

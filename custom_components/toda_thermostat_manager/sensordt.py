from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from .const import DOMAIN

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    async_add_entities([TodaBlockDTBufferSensor(hass, entry)], update_before_add=True)

class TodaBlockDTBufferSensor(SensorEntity):
    _attr_name = "ToDa BlockDT Buffer"
    _attr_unique_id = "toda_blockdt_buffer"
    _attr_icon = "mdi:pencil-box-outline"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry

    @property
    def native_value(self):
        return "ready"

    @property
    def extra_state_attributes(self):
        state = self.hass.states.get("sensor.toda_blockdt_buffer")
        if not state:
            return {"active": False}
        return state.attributes or {}
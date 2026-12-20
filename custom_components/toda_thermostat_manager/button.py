from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .install_button import InstallDashboardButton


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
):
    async_add_entities(
        [
            AddThermostatButton(hass, entry),
            RemoveThermostatButton(hass, entry),
            InstallDashboardButton(hass, entry),
        ]
    )


class BaseThermostatButton(ButtonEntity):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.hass = hass
        self.entry = entry
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_has_entity_name = True

    @property
    def entities(self):
        return list(self.hass.data[DOMAIN][self.entry.entry_id]["entities"])

    def save_entities(self, updated):
        self.hass.config_entries.async_update_entry(
            self.entry,
            data={"entities": updated},
        )
        self.hass.data[DOMAIN][self.entry.entry_id]["entities"] = updated


class AddThermostatButton(BaseThermostatButton):
    _attr_name = "Voeg Thermostaat Toe"

    async def async_press(self) -> None:
        entities = self.entities

        available = sorted(
            state.entity_id
            for state in self.hass.states.async_all()
            if state.domain == "climate"
            and state.entity_id not in entities
        )

        if not available:
            return

        entities.append(available[0])
        self.save_entities(entities)


class RemoveThermostatButton(BaseThermostatButton):
    _attr_name = "Verwijder Thermostaat"

    async def async_press(self) -> None:
        entities = self.entities

        if not entities:
            return

        entities.pop()
        self.save_entities(entities)

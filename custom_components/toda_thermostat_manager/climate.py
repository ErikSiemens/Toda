from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """
    Dummy climate platform for toda_thermostat_manager.

    This integration does not expose its own ClimateEntity objects.
    Climate control is handled via existing HA climate entities
    and the scheduler/manager logic.

    This file exists only to satisfy Home Assistant platform loading.
    """
    # No entities to add
    return
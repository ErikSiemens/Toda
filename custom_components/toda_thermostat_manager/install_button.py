"""Manual retry button for the ToDa dashboard install.

The dashboard is installed automatically when the integration is configured.
This button remains as a way to re-apply the packaged cards after changing a
dashboard by hand; it hides itself after a successful press.
"""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory

from .dashboard_setup import async_try_install_dashboard

_LOGGER = logging.getLogger(__name__)


class InstallDashboardButton(ButtonEntity):
    """Re-apply the ToDa dashboard cards and then hide this button."""

    _attr_has_entity_name = True
    _attr_name = "Install ToDa dashboard"
    _attr_icon = "mdi:view-dashboard-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_install_dashboard"

    async def async_press(self) -> None:
        """Install dashboard and hide this button on success."""
        data = {**(self.entry.data or {}), **(self.entry.options or {})}
        result = await async_try_install_dashboard(self.hass, data)
        if not result.get("ok"):
            return

        try:
            ent_reg = er.async_get(self.hass)
            if self.entity_id:
                ent_reg.async_update_entity(
                    self.entity_id, hidden_by=er.RegistryEntryHider.USER
                )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "ToDa dashboard install succeeded but hiding the button failed",
                exc_info=True,
            )

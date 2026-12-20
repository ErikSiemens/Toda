"""One-shot dashboard install button for ToDa."""

from __future__ import annotations

import logging

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory

from .const import beheer_view_from_config
from .dashboard_setup import async_install_dashboard

_LOGGER = logging.getLogger(__name__)

# Frontend cards used by the packaged dashboard cards. Each entry is
# (resource filename fragment, display name, HACS owner/repository).
REQUIRED_FRONTEND_CARDS = (
    ("mushroom.js", "Mushroom", "piitaya/lovelace-mushroom"),
    ("auto-entities.js", "auto-entities", "thomasloven/lovelace-auto-entities"),
    ("button-card.js", "button-card", "custom-cards/button-card"),
    ("layout-card.js", "layout-card", "thomasloven/lovelace-layout-card"),
    ("card-mod.js", "card-mod", "thomasloven/lovelace-card-mod"),
)


def _missing_frontend_cards(hass: HomeAssistant) -> list[tuple[str, str, str]]:
    """Return required cards whose JS resource is not registered in Lovelace."""
    lovelace_data = hass.data.get("lovelace")
    resources = getattr(lovelace_data, "resources", None)
    items = resources.async_items() if resources is not None else []
    urls = " ".join(str(item.get("url") or "") for item in items).lower()
    return [card for card in REQUIRED_FRONTEND_CARDS if card[0] not in urls]


class InstallDashboardButton(ButtonEntity):
    """Button that installs the ToDa dashboard cards and then hides itself."""

    _attr_has_entity_name = True
    _attr_name = "Installeer ToDa dashboard"
    _attr_icon = "mdi:view-dashboard-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_install_dashboard"

    async def async_press(self) -> None:
        """Install dashboard and hide this button on success."""
        entry = self.entry
        data = {**(entry.data or {}), **(entry.options or {})}
        dashboard, view = beheer_view_from_config(data)
        hidden_dashboard = (data.get("hidden_dashboard") or "").strip() or dashboard
        hidden_view = (data.get("hidden_view") or "").strip() or "ToDa"
        hidden_title = (data.get("hidden_view_title") or "").strip() or "ToDa"

        if not dashboard or not view:
            _LOGGER.error(
                "ToDa dashboard install: set 'beheer_view' to '<dashboard>/<view>' "
                "in the integration options first (got %r)",
                data.get("beheer_view"),
            )
            persistent_notification.async_create(
                self.hass,
                "ToDa dashboard install mislukt: stel bij Configure het veld "
                "'Beheer view' in als dashboard/view (bijv. toda-overview/tijdelijk).",
                title="ToDa",
                notification_id="toda_install_dashboard",
            )
            return

        missing = _missing_frontend_cards(self.hass)
        if missing:
            lines = []
            for _filename, name, repository in missing:
                owner, repo = repository.split("/", 1)
                link = (
                    "https://my.home-assistant.io/redirect/hacs_repository/"
                    f"?owner={owner}&repository={repo}&category=plugin"
                )
                lines.append(f"- [{name}]({link})")
            _LOGGER.warning(
                "ToDa dashboard install skipped, missing frontend cards: %s",
                ", ".join(name for _f, name, _r in missing),
            )
            persistent_notification.async_create(
                self.hass,
                "ToDa dashboard install is niet gestart: deze frontend cards "
                "ontbreken in Lovelace:\n\n"
                + "\n".join(lines)
                + "\n\nInstalleer ze via HACS (Frontend/Dashboard), vernieuw "
                "daarna de browser en druk de knop opnieuw.",
                title="ToDa",
                notification_id="toda_install_dashboard",
            )
            return

        try:
            await async_install_dashboard(
                self.hass,
                dashboard_url_path=dashboard,
                target_view_path=view,
                hidden_dashboard_url_path=hidden_dashboard,
                hidden_view_path=hidden_view,
                hidden_view_title=hidden_title,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("ToDa dashboard install failed")
            persistent_notification.async_create(
                self.hass,
                "ToDa dashboard install mislukt. Controleer de logs voor details. "
                "De knop blijft zichtbaar zodat je het opnieuw kunt proberen.",
                title="ToDa",
                notification_id="toda_install_dashboard",
            )
            return

        # Hide this button after successful install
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

        persistent_notification.async_create(
            self.hass,
            f"ToDa dashboard geïnstalleerd: beheer '{dashboard}/{view}', "
            f"verborgen view '{hidden_dashboard}/{hidden_view}'.",
            title="ToDa",
            notification_id="toda_install_dashboard",
        )

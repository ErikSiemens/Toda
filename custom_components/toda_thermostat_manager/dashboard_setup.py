"""Install ToDa cards into Lovelace storage dashboards.

Reads the packaged card YAML (kept separate from the Python code), substitutes
the configured view paths into any card references, then patches the chosen
storage dashboards through Home Assistant's Lovelace API. It does NOT touch
.storage directly.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import beheer_view_from_config

_LOGGER = logging.getLogger(__name__)

CARDS_DIR = Path(__file__).parent / "cards"
BEHEER_CARD_FILE = CARDS_DIR / "beheer_entiteiten.yaml"
OVERIGE_CARDS_FILE = CARDS_DIR / "overige_cards.yaml"

# Frontend cards used by the packaged dashboard cards. Each entry is
# (resource filename fragment, display name, HACS owner/repository).
REQUIRED_FRONTEND_CARDS = (
    ("mushroom.js", "Mushroom", "piitaya/lovelace-mushroom"),
    ("auto-entities.js", "auto-entities", "thomasloven/lovelace-auto-entities"),
    ("button-card.js", "button-card", "custom-cards/button-card"),
    ("layout-card.js", "layout-card", "thomasloven/lovelace-layout-card"),
    ("card-mod.js", "card-mod", "thomasloven/lovelace-card-mod"),
)

NOTIFICATION_ID = "toda_install_dashboard"


def _load_yaml_file(path: Path, replacements: dict[str, str] | None = None) -> Any:
    """Read a card file and substitute configured path placeholders."""
    text = path.read_text(encoding="utf-8")
    for token, value in (replacements or {}).items():
        text = text.replace(token, value)
    return yaml.safe_load(text)


def _dashboard_base(dashboard_url_path: str) -> str:
    """Return the Lovelace URL base for a storage dashboard."""
    if dashboard_url_path in (None, "", "lovelace"):
        return "/lovelace"
    return f"/lovelace-{dashboard_url_path}"


def _view_url_path(dashboard_url_path: str, view_path: str) -> str:
    return f"{_dashboard_base(dashboard_url_path)}/{view_path}"


async def async_install_dashboard(
    hass: HomeAssistant,
    *,
    dashboard_url_path: str,
    target_view_path: str,
    hidden_dashboard_url_path: str,
    hidden_view_path: str,
    hidden_view_title: str,
) -> None:
    """Add the beheer card to a view and create a hidden subview for the rest.

    The hidden subview may live in a different dashboard than the beheer view.
    """
    lovelace_data = hass.data.get("lovelace")
    if lovelace_data is None:
        raise HomeAssistantError("Lovelace is not loaded")

    dashboards = getattr(lovelace_data, "dashboards", None)
    if not dashboards:
        raise HomeAssistantError("No Lovelace dashboards found")

    hidden_dashboard_url_path = hidden_dashboard_url_path or dashboard_url_path
    for key in (dashboard_url_path, hidden_dashboard_url_path):
        if key not in dashboards:
            available = ", ".join(str(k) for k in dashboards.keys())
            raise HomeAssistantError(
                f"Dashboard '{key}' not found (available: {available})"
            )

    beheer_view_url = _view_url_path(dashboard_url_path, target_view_path)
    hidden_view_url = _view_url_path(hidden_dashboard_url_path, hidden_view_path)
    replacements = {
        "__TODA_BEHEER_VIEW_PATH__": beheer_view_url,
        "__TODA_HIDDEN_VIEW_PATH__": hidden_view_url,
    }

    beheer_card = await hass.async_add_executor_job(
        _load_yaml_file, BEHEER_CARD_FILE, replacements
    )
    overige_cards = await hass.async_add_executor_job(
        _load_yaml_file, OVERIGE_CARDS_FILE, replacements
    )
    if not isinstance(overige_cards, list):
        raise HomeAssistantError("overige_cards.yaml must contain a YAML list of cards")

    beheer_dashboard = dashboards[dashboard_url_path]
    hidden_dashboard = dashboards[hidden_dashboard_url_path]
    same_dashboard = dashboard_url_path == hidden_dashboard_url_path

    config_beheer = await beheer_dashboard.async_load(force=False)
    config_beheer = dict(config_beheer) if isinstance(config_beheer, dict) else {}
    views_beheer = list(config_beheer.get("views") or [])

    if same_dashboard:
        config_hidden = config_beheer
        views_hidden = views_beheer
    else:
        config_hidden = await hidden_dashboard.async_load(force=False)
        config_hidden = dict(config_hidden) if isinstance(config_hidden, dict) else {}
        views_hidden = list(config_hidden.get("views") or [])

    target_idx = None
    for idx, view in enumerate(views_beheer):
        if isinstance(view, dict) and view.get("path") == target_view_path:
            target_idx = idx
            break
    if target_idx is None:
        raise HomeAssistantError(
            f"View '{target_view_path}' not found in dashboard '{dashboard_url_path}'"
        )

    target = dict(views_beheer[target_idx])
    target_cards = list(target.get("cards") or [])
    # Idempotent: a second button press must not append a duplicate card.
    if beheer_card not in target_cards:
        target_cards.append(beheer_card)
    target["cards"] = target_cards
    views_beheer[target_idx] = target

    subview = {
        "title": hidden_view_title,
        "path": hidden_view_path,
        "subview": True,
        "back_path": beheer_view_url,
        "cards": overige_cards,
    }
    sub_idx = None
    for idx, view in enumerate(views_hidden):
        if isinstance(view, dict) and view.get("path") == hidden_view_path:
            sub_idx = idx
            break
    if sub_idx is None:
        views_hidden.append(subview)
    else:
        views_hidden[sub_idx] = subview

    config_beheer["views"] = views_beheer
    config_hidden["views"] = views_hidden

    await beheer_dashboard.async_save(config_beheer)
    if not same_dashboard:
        await hidden_dashboard.async_save(config_hidden)

    _LOGGER.info(
        "ToDa dashboard installed: beheer=%s/%s hidden=%s/%s",
        dashboard_url_path,
        target_view_path,
        hidden_dashboard_url_path,
        hidden_view_path,
    )


def missing_frontend_cards(hass: HomeAssistant) -> list[tuple[str, str, str]]:
    """Return required cards whose JS resource is not registered in Lovelace."""
    lovelace_data = hass.data.get("lovelace")
    resources = getattr(lovelace_data, "resources", None)
    items = resources.async_items() if resources is not None else []
    urls = " ".join(str(item.get("url") or "") for item in items).lower()
    return [card for card in REQUIRED_FRONTEND_CARDS if card[0] not in urls]


async def async_try_install_dashboard(hass: HomeAssistant, data: dict) -> bool:
    """Install the packaged cards from config data and report via notification.

    Shared by the config flow/options flow (automatic install) and the manual
    install button. Returns True only when the dashboard write succeeded.
    """
    dashboard, view = beheer_view_from_config(data)
    hidden_dashboard = (data.get("hidden_dashboard") or "").strip() or dashboard
    hidden_view = (data.get("hidden_view") or "").strip() or "ToDa"
    hidden_title = (data.get("hidden_view_title") or "").strip() or "ToDa"

    if not dashboard or not view:
        _LOGGER.error(
            "ToDa dashboard install: invalid beheer_view %r", data.get("beheer_view")
        )
        persistent_notification.async_create(
            hass,
            "ToDa dashboard install mislukt: kies bij Beheer view een bestaande "
            "dashboard/view uit de lijst.",
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return False

    missing = missing_frontend_cards(hass)
    if missing:
        lines = []
        for _filename, name, repository in missing:
            owner, repo = repository.split("/", 1)
            link = (
                "https://my.home-assistant.io/redirect/marketplace_repository/"
                f"?owner={owner}&repository={repo}"
            )
            lines.append(f"- [{name}]({link})")
        _LOGGER.warning(
            "ToDa dashboard install skipped, missing frontend cards: %s",
            ", ".join(name for _f, name, _r in missing),
        )
        persistent_notification.async_create(
            hass,
            "ToDa dashboard niet geïnstalleerd: deze cards ontbreken en zijn "
            "nodig voor een goede werking van ToDa:\n\n"
            + "\n".join(lines)
            + "\n\nKlik op een card om hem in Marketplace te openen en klik op "
            "Installeren. Installeer alle ontbrekende cards, vernieuw daarna de "
            "browser en sla de ToDa-configuratie opnieuw op (Configure → Opslaan).",
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return False

    try:
        await async_install_dashboard(
            hass,
            dashboard_url_path=dashboard,
            target_view_path=view,
            hidden_dashboard_url_path=hidden_dashboard,
            hidden_view_path=hidden_view,
            hidden_view_title=hidden_title,
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("ToDa dashboard install failed")
        persistent_notification.async_create(
            hass,
            "ToDa dashboard install mislukt. Controleer de logs voor details. "
            "Sla de configuratie opnieuw op om het te herhalen.",
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return False

    persistent_notification.async_create(
        hass,
        f"ToDa dashboard geïnstalleerd: beheer '{dashboard}/{view}', "
        f"verborgen view '{hidden_dashboard}/{hidden_view}'.",
        title="ToDa",
        notification_id=NOTIFICATION_ID,
    )
    return True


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

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

_LOGGER = logging.getLogger(__name__)

CARDS_DIR = Path(__file__).parent / "cards"
BEHEER_CARD_FILE = CARDS_DIR / "beheer_entiteiten.yaml"
OVERIGE_CARDS_FILE = CARDS_DIR / "overige_cards.yaml"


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

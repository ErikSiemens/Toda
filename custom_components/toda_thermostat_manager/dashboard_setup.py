"""Install ToDa cards into Lovelace storage dashboards.

Reads the packaged card YAML (kept separate from the Python code), substitutes
the configured view paths into any card references, then patches the chosen
storage dashboards through Home Assistant's Lovelace API. It does NOT touch
.storage directly.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, NamedTuple

import aiohttp
import yaml

from homeassistant.components import frontend, persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import beheer_view_from_config

_LOGGER = logging.getLogger(__name__)

CARDS_DIR = Path(__file__).parent / "cards"
BEHEER_CARD_FILE = CARDS_DIR / "beheer_entiteiten.yaml"
OVERIGE_CARDS_FILE = CARDS_DIR / "overige_cards.yaml"


class FrontendCard(NamedTuple):
    """A required Lovelace card and its pinned official JS download."""

    filename: str
    name: str
    repository: str
    url: str
    version: str


# Frontend cards used by the packaged dashboard cards. The installer downloads
# any missing JS from these pinned official releases into <config>/www/community
# and registers it as a Lovelace resource — no external links or Marketplace
# detours for the user.
REQUIRED_FRONTEND_CARDS: tuple[FrontendCard, ...] = (
    FrontendCard(
        "mushroom.js",
        "Mushroom",
        "piitaya/lovelace-mushroom",
        "https://github.com/piitaya/lovelace-mushroom/releases/download/v5.5.1/mushroom.js",
        "v5.5.1",
    ),
    FrontendCard(
        "auto-entities.js",
        "auto-entities",
        "thomasloven/lovelace-auto-entities",
        "https://raw.githubusercontent.com/thomasloven/lovelace-auto-entities/v1.16.1/auto-entities.js",
        "v1.16.1",
    ),
    FrontendCard(
        "button-card.js",
        "button-card",
        "custom-cards/button-card",
        "https://github.com/custom-cards/button-card/releases/download/v7.1.1/button-card.js",
        "v7.1.1",
    ),
    FrontendCard(
        "layout-card.js",
        "layout-card",
        "thomasloven/lovelace-layout-card",
        "https://raw.githubusercontent.com/thomasloven/lovelace-layout-card/v2.4.7/layout-card.js",
        "v2.4.7",
    ),
    FrontendCard(
        "card-mod.js",
        "card-mod",
        "thomasloven/lovelace-card-mod",
        "https://raw.githubusercontent.com/thomasloven/lovelace-card-mod/v4.2.1/card-mod.js",
        "v4.2.1",
    ),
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


def _is_beheer_card(card: Any) -> bool:
    """Identify any version of the packaged ToDa beheer card by its title.

    An exact JSON match fails after an upgrade that changes the card (for
    example when a new action block is added), leaving two copies in the view.
    """
    if not isinstance(card, dict) or not isinstance(card.get("cards"), list):
        return False
    for child in card["cards"]:
        if isinstance(child, dict) and child.get("type") == "markdown":
            if "Beheer Climate Entiteiten" in str(child.get("content") or ""):
                return True
    return False


def _place_beheer_card(cards: list, beheer_card: dict) -> list:
    """Replace any earlier version of the beheer card with exactly one copy."""
    result: list[Any] = []
    placed = False
    for card in cards:
        if _is_beheer_card(card):
            if not placed:
                result.append(beheer_card)
                placed = True
            continue
        result.append(card)
    if not placed:
        result.append(beheer_card)
    return result


async def async_install_dashboard(
    hass: HomeAssistant,
    *,
    dashboard_url_path: str,
    target_view_path: str,
    hidden_dashboard_url_path: str,
    hidden_view_path: str,
    hidden_view_title: str,
    navigation_path: str = "",
) -> None:
    """Add the beheer card to a view and create the ToDa view for the rest.

    Sections views receive the card in their first section; other views use
    their cards list. The ToDa view is a normal, visible tab and may live in a
    different dashboard than the beheer view.
    """
    lovelace_data = hass.data.get("lovelace")
    if lovelace_data is None:
        raise HomeAssistantError("Lovelace is not loaded")

    dashboards = getattr(lovelace_data, "dashboards", None) or {}

    def _get_dashboard(key: str):
        if key in dashboards:
            return dashboards[key]
        if key == "lovelace":
            # Fresh HA may store default dashboard under None.
            if None in dashboards:
                return dashboards[None]
            # Some builds expose it as attribute.
            default = getattr(lovelace_data, "config", None)
            if default is not None and hasattr(default, "async_load"):
                return default
        return None

    hidden_dashboard_url_path = hidden_dashboard_url_path or dashboard_url_path


    beheer_view_url = _view_url_path(dashboard_url_path, target_view_path)
    hidden_view_url = _view_url_path(hidden_dashboard_url_path, hidden_view_path)
    nav_path = (navigation_path or "").strip()
    if nav_path and not nav_path.startswith("/"):
        nav_path = "/" + nav_path
    replacements = {
        "__TODA_BEHEER_VIEW_PATH__": beheer_view_url,
        "__TODA_HIDDEN_VIEW_PATH__": hidden_view_url,
        "__TODA_NAVIGATION_PATH__": nav_path,
    }

    beheer_card = await hass.async_add_executor_job(
        _load_yaml_file, BEHEER_CARD_FILE, replacements
    )
    overige_cards = await hass.async_add_executor_job(
        _load_yaml_file, OVERIGE_CARDS_FILE, replacements
    )
    if not isinstance(overige_cards, list):
        raise HomeAssistantError("overige_cards.yaml must contain a YAML list of cards")

    beheer_dashboard = _get_dashboard(dashboard_url_path)
    hidden_dashboard = _get_dashboard(hidden_dashboard_url_path)
    if beheer_dashboard is None or hidden_dashboard is None:
        available = ", ".join(str(k) for k in dashboards.keys())
        raise HomeAssistantError(
            f"Dashboard '{dashboard_url_path if beheer_dashboard is None else hidden_dashboard_url_path}' not found (available: {available})"
        )
    same_dashboard = dashboard_url_path == hidden_dashboard_url_path

    async def _load_config(config_obj: Any) -> dict:
        # A fresh install starts with an auto-generated default dashboard; its
        # async_load() raises ConfigNotFound because no storage config exists yet.
        try:
            conf = await config_obj.async_load(force=False)
        except Exception as err:  # noqa: BLE001 - ConfigNotFound on auto-gen dashboards
            _LOGGER.debug("ToDa: dashboard has no stored config yet (%s)", err)
            return {}
        return dict(conf) if isinstance(conf, dict) else {}

    config_beheer = await _load_config(beheer_dashboard)
    views_beheer = list(config_beheer.get("views") or [])

    if same_dashboard:
        config_hidden = config_beheer
        views_hidden = views_beheer
    else:
        config_hidden = await _load_config(hidden_dashboard)
        views_hidden = list(config_hidden.get("views") or [])

    target_idx = None
    for idx, view in enumerate(views_beheer):
        if not isinstance(view, dict):
            continue
        view_path = view.get("path")
        # Views without an explicit path are addressed by their index in HA.
        if view_path == target_view_path or (
            not view_path and str(idx) == target_view_path
        ):
            target_idx = idx
            break
    if target_idx is None:
        # Fresh installs may not have a stored view yet; create it.
        title = "Home" if target_view_path == "home" else target_view_path
        views_beheer.append({"title": title, "path": target_view_path, "cards": []})
        target_idx = len(views_beheer) - 1
        _LOGGER.info(
            "ToDa: view '%s' not found in '%s', creating it",
            target_view_path,
            dashboard_url_path,
        )

    target = dict(views_beheer[target_idx])
    if target.get("type") == "sections" or isinstance(target.get("sections"), list):
        # Sections views ignore "cards"; the beheer card must live in a section.
        # Remove a stale copy that an older installer left in "cards".
        target["cards"] = [
            card
            for card in (target.get("cards") or [])
            if not _is_beheer_card(card)
        ]
        sections = [
            dict(section)
            for section in (target.get("sections") or [])
            if isinstance(section, dict)
        ]
        if not sections:
            sections = [{"type": "grid", "cards": []}]
        first = dict(sections[0])
        first["cards"] = _place_beheer_card(
            list(first.get("cards") or []), beheer_card
        )
        sections[0] = first
        target["sections"] = sections
    else:
        target["cards"] = _place_beheer_card(
            list(target.get("cards") or []), beheer_card
        )
    views_beheer[target_idx] = target

    toda_view = {
        "title": hidden_view_title,
        "path": hidden_view_path,
        "cards": overige_cards,
    }
    sub_idx = None
    for idx, view in enumerate(views_hidden):
        if isinstance(view, dict) and view.get("path") == hidden_view_path:
            sub_idx = idx
            break
    if sub_idx is None:
        views_hidden.append(toda_view)
    else:
        views_hidden[sub_idx] = toda_view

    config_beheer["views"] = views_beheer
    config_hidden["views"] = views_hidden

    await beheer_dashboard.async_save(config_beheer)
    if not same_dashboard:
        await hidden_dashboard.async_save(config_hidden)

    _LOGGER.info(
        "ToDa dashboard installed: management=%s/%s hidden=%s/%s",
        dashboard_url_path,
        target_view_path,
        hidden_dashboard_url_path,
        hidden_view_path,
    )


async def _async_registered_resource_urls(hass: HomeAssistant) -> list[str]:
    """Return URLs from Lovelace resources and frontend.extra_module_url."""
    resources = getattr(hass.data.get("lovelace"), "resources", None)
    urls: list[str] = []
    if resources is not None:
        await resources.async_get_info()
        urls.extend(
            str(item.get("url") or "") for item in (resources.async_items() or [])
        )
    extra_modules = hass.data.get(frontend.DATA_EXTRA_MODULE_URL)
    if extra_modules is not None:
        urls.extend(str(url) for url in (getattr(extra_modules, "urls", None) or []))
    return urls


async def async_missing_frontend_cards(hass: HomeAssistant) -> list[FrontendCard]:
    """Return required cards whose JS is not loaded by Lovelace or frontend."""
    combined = " ".join(await _async_registered_resource_urls(hass)).lower()
    return [card for card in REQUIRED_FRONTEND_CARDS if card.filename not in combined]


def _write_card_file(path: Path, content: bytes) -> None:
    """Write a downloaded card JS atomically inside <config>/www/community."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".toda_tmp")
    tmp.write_bytes(content)
    tmp.replace(path)


def _card_resource_url(card: FrontendCard) -> str:
    folder = card.repository.split("/", 1)[1]
    return f"/local/community/{folder}/{card.filename}?v={card.version}"


async def async_ensure_frontend_cards(hass: HomeAssistant) -> list[str]:
    """Download and register any missing required cards; return unresolved names."""
    missing = await async_missing_frontend_cards(hass)
    if not missing:
        return []

    resources = getattr(hass.data.get("lovelace"), "resources", None)
    can_register = resources is not None and hasattr(resources, "async_create_item")
    session = async_get_clientsession(hass)
    failed: list[str] = []

    for card in missing:
        try:
            async with session.get(
                card.url, timeout=aiohttp.ClientTimeout(total=45)
            ) as response:
                response.raise_for_status()
                content = await response.read()
            if len(content) < 1000 or content.lstrip()[:15].lower().startswith(
                (b"<!doctype", b"<html")
            ):
                raise ValueError("downloaded content is not a JavaScript bundle")
            target = Path(
                hass.config.path(
                    "www", "community", card.repository.split("/", 1)[1], card.filename
                )
            )
            await hass.async_add_executor_job(_write_card_file, target, content)
            if not can_register:
                raise HomeAssistantError("Lovelace resources are in YAML mode")
            url = _card_resource_url(card)
            if url not in await _async_registered_resource_urls(hass):
                await resources.async_create_item({"res_type": "module", "url": url})
            _LOGGER.info("ToDa installed frontend card %s (%s)", card.name, url)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("ToDa failed to install frontend card %s", card.name)
            failed.append(card.name)

    still_missing = await async_missing_frontend_cards(hass)
    return sorted({*(card.name for card in still_missing), *failed})


def _card_install_failed_message(names: list[str]) -> tuple[str, str]:
    """Return (human message, notification markdown) when auto-install failed."""
    joined = ", ".join(names)
    message = (
        f"Could not install required frontend cards: {joined}. "
        "Check the Home Assistant internet connection and submit again."
    )
    notification = (
        "ToDa dashboard install failed: could not install these required frontend "
        f"cards: {joined}.\n\nCheck the Home Assistant internet connection, then "
        "hard refresh the screen (PC: Ctrl+F5) and submit the ToDa configuration "
        "again (Configure → Submit).\n\n"
    )
    return message, notification


async def async_try_install_dashboard(hass: HomeAssistant, data: dict) -> dict:
    """Install the packaged cards from config data and report via notification.

    Shared by the config flow/options flow (automatic install) and the manual
    install button. Returns {"ok": True} on success, otherwise
    {"ok": False, "reason": "...", "message": "...", "missing": [...]}.
    """
    from .helper_entities import async_ensure_helpers

    await async_ensure_helpers(hass)
    dashboard, view = beheer_view_from_config(data)
    hidden_dashboard = (data.get("hidden_dashboard") or "").strip() or dashboard
    hidden_view = (data.get("hidden_view") or "").strip() or "ToDa"
    hidden_title = (data.get("hidden_view_title") or "").strip() or "ToDa"

    if not dashboard or not view:
        _LOGGER.error(
            "ToDa dashboard install: invalid management view %r", data.get("beheer_view")
        )
        message = "ToDa dashboard install failed: select an existing management dashboard/view."
        persistent_notification.async_create(
            hass,
            message,
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return {"ok": False, "reason": "invalid_beheer_view", "message": message}

    unresolved = await async_ensure_frontend_cards(hass)
    if unresolved:
        message, notification = _card_install_failed_message(unresolved)
        _LOGGER.warning(
            "ToDa dashboard install skipped, frontend cards could not be installed: %s",
            ", ".join(unresolved),
        )
        persistent_notification.async_create(
            hass,
            notification,
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return {
            "ok": False,
            "reason": "card_install_failed",
            "message": message,
            "missing": unresolved,
        }

    try:
        await async_install_dashboard(
            hass,
            dashboard_url_path=dashboard,
            target_view_path=view,
            hidden_dashboard_url_path=hidden_dashboard,
            hidden_view_path=hidden_view,
            hidden_view_title=hidden_title,
            navigation_path=(data.get("navigation_path") or "").strip(),
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("ToDa dashboard install failed")
        message = "ToDa dashboard install failed. Check the logs for details, then save the configuration again to retry."
        persistent_notification.async_create(
            hass,
            message,
            title="ToDa",
            notification_id=NOTIFICATION_ID,
        )
        return {"ok": False, "reason": "install_failed", "message": message}

    persistent_notification.async_create(
        hass,
        f"ToDa dashboard installed: management '{dashboard}/{view}', "
        f"ToDa tab '{hidden_dashboard}/{hidden_view}'. "
        "Then hard refresh the screen (PC: Ctrl+F5).",
        title="ToDa",
        notification_id=NOTIFICATION_ID,
    )
    return {"ok": True}


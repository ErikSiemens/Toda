"""Config flow for Thermostat Manager (ToDa)."""

from __future__ import annotations

from typing import Any

try:
    import probatio as vol
except ImportError:  # pragma: no cover - legacy Home Assistant
    import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components import frontend
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

try:
    from homeassistant import data_entry_flow

    _Required = data_entry_flow.Required
    _Optional = data_entry_flow.Optional
    _SUPPORTS_VISIBLE = True
except ImportError:  # pragma: no cover - legacy Home Assistant
    _Required = vol.Required
    _Optional = vol.Optional
    _SUPPORTS_VISIBLE = False

from .const import DOMAIN
from .dashboard_setup import async_try_install_dashboard

# Sentinel values used by the dropdowns for "not set". They are translated
# back to the internal empty string by _normalize().
SAME_DASHBOARD = "__same__"
NO_NAVIGATION = "__none__"

DEFAULTS = {
    "beheer_view": "",
    "hidden_dashboard": "",
    "hidden_view": "ToDa",
    "hidden_view_title": "ToDa",
    "navigation_path": "",
}


def _collect_views(conf: Any) -> list[tuple[str, str]]:
    """Return (path, title) pairs for every existing view in a Lovelace config.

    Home Assistant addresses views without an explicit ``path`` by their index
    ("0", "1", ...), so those views are included too instead of being skipped.
    """
    views: list[tuple[str, str]] = []
    if not isinstance(conf, dict):
        return views
    for idx, view in enumerate(conf.get("views") or []):
        if not isinstance(view, dict):
            continue
        path = view.get("path")
        if path is None or str(path).strip() == "":
            path = str(idx)
        path = str(path).strip()
        title = str(view.get("title") or "").strip()
        if not title:
            title = "Home" if idx == 0 else f"View {idx + 1}"
        views.append((path, title))
    return views


async def _async_lovelace_choices(
    hass: HomeAssistant,
) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """Return (dashboard key, label, [(view_path, view_title), ...]) for writable dashboards.

    Only Lovelace dashboards that Home Assistant can write to are offered. The
    default dashboard is exposed as "lovelace" and labelled "Overview" (the
    name shown in Home Assistant's sidebar); YAML-mode dashboards are skipped
    because the installer cannot save into them. On a fresh install the default
    dashboard is auto-generated (async_load raises ConfigNotFound); offer
    "Overview / Home" so the installer can create the views there.
    """
    lovelace = hass.data.get("lovelace")
    dashboards = dict(getattr(lovelace, "dashboards", None) or {})
    yaml_dashboards = getattr(lovelace, "yaml_dashboards", None) or {}
    panels = hass.data.get(frontend.DATA_PANELS) or {}

    def _label(key: str, url_path: Any) -> str:
        if key == "lovelace":
            return "Overview"
        panel = panels.get(url_path)
        title = getattr(panel, "sidebar_title", None)
        if isinstance(title, str) and title.strip() and not title.startswith("component."):
            return title.strip()
        return key

    # Prefer the real "lovelace" entry over the legacy None entry when HA has
    # migrated the default dashboard into the dashboards collection.
    ordered = sorted(
        dashboards.items(),
        key=lambda item: (0 if item[0] == "lovelace" else 1, str(item[0])),
    )

    by_key: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    for url_path, config_obj in ordered:
        if url_path in yaml_dashboards:
            continue
        key = "lovelace" if url_path in (None, "lovelace") else str(url_path)
        if key in by_key:
            continue
        conf = None
        try:
            conf = await config_obj.async_load(force=False)
        except Exception:  # noqa: BLE001 - auto-gen/broken dashboard must not block flow
            conf = None

        views = _collect_views(conf)
        if key == "lovelace" and not views:
            views = [("home", "Home")]
        by_key[key] = (_label(key, url_path), views)

    if "lovelace" not in by_key:
        by_key["lovelace"] = ("Overview", [("home", "Home")])

    return [(key, label, views) for key, (label, views) in by_key.items()]


def _add_current(options: list[dict[str, str]], current: str) -> None:
    """Keep a stored value selectable even if its dashboard no longer exists."""
    if current and current not in {option["value"] for option in options}:
        options.insert(0, {"value": current, "label": f"{current} (current)"})


def _select(options: list[dict[str, str]]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            mode=selector.SelectSelectorMode.DROPDOWN,
            custom_value=True,
        )
    )


def _marker(required: bool, name: str, **kwargs: Any) -> Any:
    """Create a schema marker, adding visible= only when HA supports it."""
    if not _SUPPORTS_VISIBLE:
        kwargs.pop("visible", None)
    factory = _Required if required else _Optional
    return factory(name, **kwargs)


async def _form_schema(
    hass: HomeAssistant, values: dict | None = None
) -> vol.Schema:
    """Build the 2-field form with an advanced toggle that reveals extra fields."""
    values = {**DEFAULTS, **(values or {})}
    choices = await _async_lovelace_choices(hass)

    beheer_options: list[dict[str, str]] = []
    dashboard_options: list[dict[str, str]] = [
        {"value": SAME_DASHBOARD, "label": "Same as management view"}
    ]

    for dashboard, label, views in choices:
        dashboard_options.append({"value": dashboard, "label": label})
        for view_path, view_title in views:
            beheer_options.append(
                {
                    "value": f"{dashboard}/{view_path}",
                    "label": f"{label} / {view_title}",
                }
            )

    beheer_default = (values.get("beheer_view") or "").strip()
    if not beheer_default or beheer_default not in {
        option["value"] for option in beheer_options
    }:
        beheer_default = beheer_options[0]["value"] if beheer_options else "lovelace/home"
    _add_current(beheer_options, (values.get("beheer_view") or "").strip())

    dashboard_default = (values.get("hidden_dashboard") or "").strip() or SAME_DASHBOARD
    _add_current(dashboard_options, (values.get("hidden_dashboard") or "").strip())

    navigation_default = (values.get("navigation_path") or "").strip() or NO_NAVIGATION
    navigation_options: list[dict[str, str]] = [
        {"value": NO_NAVIGATION, "label": "None (open the ToDa tab)"}
    ]
    _add_current(navigation_options, (values.get("navigation_path") or "").strip())

    visible_advanced = {"field": "show_advanced_options", "value": True}

    return vol.Schema(
        {
            _marker(True, "beheer_view", default=beheer_default): _select(
                beheer_options
            ),
            _marker(False, "hidden_dashboard", default=dashboard_default): _select(
                dashboard_options
            ),
            _marker(False, "show_advanced_options", default=False): (
                selector.BooleanSelector()
            ),
            _marker(
                False,
                "hidden_view",
                default=(values.get("hidden_view") or "ToDa").strip() or "ToDa",
                visible=visible_advanced,
            ): selector.TextSelector(),
            _marker(
                False,
                "hidden_view_title",
                default=(values.get("hidden_view_title") or "ToDa").strip() or "ToDa",
                visible=visible_advanced,
            ): selector.TextSelector(),
            _marker(
                False,
                "navigation_path",
                default=navigation_default,
                visible=visible_advanced,
            ): _select(navigation_options),
        }
    )


def _resolve_beheer_view(value: str, choices: list[tuple[str, str, list[tuple[str, str]]]]) -> str:
    """Map typed dashboard titles/paths (e.g. 'Overview') onto a real dashboard/view."""
    value = value.strip()
    if not value:
        return value

    if "/" not in value:
        # "Overview" or "lovelace" means the first existing view of that dashboard.
        for key, label, views in choices:
            if value.casefold() in {key.casefold(), label.casefold()}:
                return f"{key}/{views[0][0]}" if views else f"{key}/home"
        return value

    dashboard_part, view_part = (part.strip() for part in value.split("/", 1))
    for key, label, views in choices:
        if dashboard_part.casefold() not in {key.casefold(), label.casefold()}:
            continue
        for view_path, view_title in views:
            if view_part.casefold() in {view_path.casefold(), view_title.casefold()}:
                return f"{key}/{view_path}"
        return f"{key}/{view_part}"
    return value


def _resolve_dashboard(value: str, choices: list[tuple[str, str, list[tuple[str, str]]]]) -> str:
    """Map a typed dashboard title (e.g. 'Overview') onto its dashboard key."""
    value = value.strip()
    for key, label, _ in choices:
        if value.casefold() in {key.casefold(), label.casefold()}:
            return key
    return value


async def _normalize_base(hass: HomeAssistant, user_input: dict[str, Any] | None) -> dict:
    """Normalize the simple form values."""
    raw = user_input or {}
    choices = await _async_lovelace_choices(hass)
    hidden_dashboard = (raw.get("hidden_dashboard") or "").strip()
    if hidden_dashboard == SAME_DASHBOARD:
        hidden_dashboard = ""
    else:
        hidden_dashboard = _resolve_dashboard(hidden_dashboard, choices)
    return {
        "beheer_view": _resolve_beheer_view(
            (raw.get("beheer_view") or "").strip(), choices
        ),
        "hidden_dashboard": hidden_dashboard,
    }


def _normalize_advanced(user_input: dict[str, Any] | None, current: dict) -> dict:
    """Normalize advanced values; keep current values when not submitted."""
    raw = user_input or {}
    navigation_path = (raw.get("navigation_path") or current.get("navigation_path") or "").strip()
    if navigation_path == NO_NAVIGATION:
        navigation_path = ""
    return {
        "hidden_view": (raw.get("hidden_view") or current.get("hidden_view") or "ToDa").strip()
        or "ToDa",
        "hidden_view_title": (
            raw.get("hidden_view_title") or current.get("hidden_view_title") or "ToDa"
        ).strip()
        or "ToDa",
        "navigation_path": navigation_path,
    }


def _valid_beheer_view(values: dict) -> bool:
    raw = (values.get("beheer_view") or "").strip()
    if "/" not in raw:
        return False
    dashboard, view = raw.split("/", 1)
    return bool(dashboard.strip()) and bool(view.strip())


async def _async_install_from_form(
    hass: HomeAssistant, user_input: dict, current: dict, errors: dict, placeholders: dict
) -> dict | None:
    """Validate and install from submitted form data; fill errors/placeholders."""
    base = await _normalize_base(hass, user_input)
    if not _valid_beheer_view(base):
        errors["beheer_view"] = "invalid_beheer_view"
        return None

    data = {**base, **_normalize_advanced(user_input, current)}
    result = await async_try_install_dashboard(hass, data)
    if result.get("ok"):
        return data

    reason = result.get("reason", "install_failed")
    if reason == "card_install_failed":
        errors["base"] = "card_install_failed"
        placeholders["cards"] = ", ".join(result.get("missing") or [])
        placeholders["missing_block"] = (
            "**Could not install required frontend cards:** "
            + placeholders["cards"]
            + "\n\nCheck the Home Assistant internet connection, then "
            "hard refresh the screen (PC: Ctrl+F5) and submit again.\n\n"
        )
    elif reason == "invalid_beheer_view":
        errors["beheer_view"] = "invalid_beheer_view"
    else:
        errors["base"] = "install_failed"
    return None


class ThermostatenManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ToDa."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        if user_input is not None:
            data = await _async_install_from_form(
                self.hass, user_input, DEFAULTS, errors, placeholders
            )
            if data is not None:
                return self.async_create_entry(
                    title="Thermostat Manager",
                    data={"entities": [], **data},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=await _form_schema(self.hass, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ThermostatenManagerOptionsFlow()


class ThermostatenManagerOptionsFlow(config_entries.OptionsFlow):
    """Edit dashboard install settings after setup."""

    async def async_step_init(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        current = {
            **DEFAULTS,
            **(self.config_entry.data or {}),
            **(self.config_entry.options or {}),
        }
        if user_input is not None:
            data = await _async_install_from_form(
                self.hass, user_input, current, errors, placeholders
            )
            if data is not None:
                return self.async_create_entry(title="", data=data)

        return self.async_show_form(
            step_id="init",
            data_schema=await _form_schema(
                self.hass, user_input if user_input is not None else current
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

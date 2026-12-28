"""Config flow for Thermostat Manager (ToDa)."""

from __future__ import annotations

from typing import Any

try:
    import probatio as vol
except ImportError:  # pragma: no cover - legacy Home Assistant
    import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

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
    """Return (path, title) pairs from a Lovelace config."""
    views: list[tuple[str, str]] = []
    if not isinstance(conf, dict):
        return views
    for view in conf.get("views") or []:
        if not isinstance(view, dict):
            continue
        path = view.get("path")
        if path is None or str(path).strip() == "":
            # Some dashboards/views have no explicit path; skip non-addressable.
            continue
        path = str(path).strip()
        title = str(view.get("title") or path).strip() or path
        views.append((path, title))
    return views


async def _async_lovelace_choices(
    hass: HomeAssistant,
) -> list[tuple[str, list[tuple[str, str]]]]:
    """Return (dashboard, [(view_path, view_title), ...]) for writable dashboards.

    Only Lovelace dashboards that Home Assistant can write to are offered. The
    default dashboard is exposed as "lovelace"; YAML-mode dashboards are skipped
    because the installer cannot save into them.
    """
    lovelace = hass.data.get("lovelace")
    dashboards = dict(getattr(lovelace, "dashboards", None) or {})
    yaml_dashboards = getattr(lovelace, "yaml_dashboards", None) or {}

    # Always consider the default dashboard on fresh installs.
    if None not in dashboards and "lovelace" not in dashboards:
        default = getattr(lovelace, "default_config", None) or getattr(lovelace, "config", None)
        if default is not None:
            dashboards[None] = default
        else:
            dashboards[None] = None

    result: list[tuple[str, list[tuple[str, str]]]] = []
    for url_path in sorted(dashboards, key=lambda key: str(key)):
        if url_path in yaml_dashboards:
            continue
        key = "lovelace" if url_path in (None, "lovelace") else str(url_path)
        config_obj = dashboards.get(url_path)
        conf = None
        if config_obj is not None:
            try:
                conf = await config_obj.async_load(force=False)
            except Exception:  # noqa: BLE001 - broken dashboard must not block flow
                conf = None
        views = _collect_views(conf)
        result.append((key, views))

    # Ensure default dashboard is present even if discovery was unusual.
    if not any(d == "lovelace" for d, _ in result):
        result.insert(0, ("lovelace", []))
    return result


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


async def _base_schema(
    hass: HomeAssistant, values: dict | None = None
) -> vol.Schema:
    """Build the 2 required choices; advanced fields stay behind a toggle."""
    values = {**DEFAULTS, **(values or {})}
    choices = await _async_lovelace_choices(hass)

    beheer_options: list[dict[str, str]] = []
    dashboard_options: list[dict[str, str]] = [
        {"value": SAME_DASHBOARD, "label": "Same as management view"}
    ]

    for dashboard, views in choices:
        dashboard_options.append({"value": dashboard, "label": dashboard})
        for view_path, view_title in views:
            beheer_options.append(
                {
                    "value": f"{dashboard}/{view_path}",
                    "label": f"{dashboard} / {view_title}",
                }
            )

    beheer_default = (values.get("beheer_view") or "").strip()
    dashboard_default = (values.get("hidden_dashboard") or "").strip() or SAME_DASHBOARD
    _add_current(beheer_options, beheer_default)
    _add_current(dashboard_options, (values.get("hidden_dashboard") or "").strip())

    # Fresh/empty installs may expose no stored views. Use a text field so the
    # user can type dashboard/view directly (e.g. lovelace/home).
    beheer_field = (
        selector.TextSelector()
        if not beheer_options
        else _select(beheer_options)
    )

    return vol.Schema(
        {
            vol.Required("beheer_view", default=beheer_default): beheer_field,
            vol.Optional("hidden_dashboard", default=dashboard_default): _select(
                dashboard_options
            ),
            vol.Optional("show_advanced_options", default=False): selector.BooleanSelector(),
        }
    )


def _advanced_schema(values: dict | None = None) -> vol.Schema:
    """Build the optional advanced form."""
    values = {**DEFAULTS, **(values or {})}
    navigation_default = (values.get("navigation_path") or "").strip() or NO_NAVIGATION
    navigation_options: list[dict[str, str]] = [
        {"value": NO_NAVIGATION, "label": "None (open the ToDa tab)"}
    ]
    _add_current(navigation_options, (values.get("navigation_path") or "").strip())

    return vol.Schema(
        {
            vol.Optional(
                "hidden_view",
                default=(values.get("hidden_view") or "ToDa").strip() or "ToDa",
            ): selector.TextSelector(),
            vol.Optional(
                "hidden_view_title",
                default=(values.get("hidden_view_title") or "ToDa").strip() or "ToDa",
            ): selector.TextSelector(),
            vol.Optional("navigation_path", default=navigation_default): _select(
                navigation_options
            ),
        }
    )


def _normalize_base(user_input: dict[str, Any] | None) -> dict:
    """Normalize the simple form values."""
    raw = user_input or {}
    hidden_dashboard = (raw.get("hidden_dashboard") or "").strip()
    if hidden_dashboard == SAME_DASHBOARD:
        hidden_dashboard = ""
    return {
        "beheer_view": (raw.get("beheer_view") or "").strip(),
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


class ThermostatenManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ToDa."""

    VERSION = 1

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    async def async_step_user(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        if user_input is not None:
            base = _normalize_base(user_input)
            if _valid_beheer_view(base):
                self._pending = base
                if user_input.get("show_advanced_options"):
                    return await self.async_step_advanced()
                data = {**base, **_normalize_advanced(None, DEFAULTS)}
                result = await async_try_install_dashboard(self.hass, data)
                if result.get("ok"):
                    return self.async_create_entry(
                        title="Thermostat Manager",
                        data={"entities": [], **data},
                    )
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
            else:
                errors["beheer_view"] = "invalid_beheer_view"

        return self.async_show_form(
            step_id="user",
            data_schema=await _base_schema(self.hass, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_advanced(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        if user_input is not None:
            data = {**self._pending, **_normalize_advanced(user_input, DEFAULTS)}
            result = await async_try_install_dashboard(self.hass, data)
            if result.get("ok"):
                return self.async_create_entry(
                    title="Thermostat Manager",
                    data={"entities": [], **data},
                )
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
            else:
                errors["base"] = "install_failed"

        return self.async_show_form(
            step_id="advanced",
            data_schema=_advanced_schema(DEFAULTS),
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ThermostatenManagerOptionsFlow()


class ThermostatenManagerOptionsFlow(config_entries.OptionsFlow):
    """Edit dashboard install settings after setup."""

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    async def async_step_init(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        current = {**DEFAULTS, **(self.config_entry.data or {}), **(self.config_entry.options or {})}
        if user_input is not None:
            base = _normalize_base(user_input)
            if _valid_beheer_view(base):
                self._pending = base
                if user_input.get("show_advanced_options"):
                    return await self.async_step_advanced()
                options = {**base, **_normalize_advanced(None, current)}
                result = await async_try_install_dashboard(self.hass, {**current, **options})
                if result.get("ok"):
                    return self.async_create_entry(title="", data=options)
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
            else:
                errors["beheer_view"] = "invalid_beheer_view"

        return self.async_show_form(
            step_id="init",
            data_schema=await _base_schema(
                self.hass, user_input if user_input is not None else current
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_advanced(self, user_input=None):
        errors = {}
        placeholders = {"missing_block": ""}
        current = {**DEFAULTS, **(self.config_entry.data or {}), **(self.config_entry.options or {})}
        if user_input is not None:
            options = {**self._pending, **_normalize_advanced(user_input, current)}
            result = await async_try_install_dashboard(self.hass, {**current, **options})
            if result.get("ok"):
                return self.async_create_entry(title="", data=options)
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
            else:
                errors["base"] = "install_failed"

        return self.async_show_form(
            step_id="advanced",
            data_schema=_advanced_schema(current),
            errors=errors,
            description_placeholders=placeholders,
        )

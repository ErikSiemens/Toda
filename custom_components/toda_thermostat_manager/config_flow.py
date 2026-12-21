"""Config flow for Thermostat Manager (ToDa)."""

from __future__ import annotations

from typing import Any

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


async def _async_lovelace_choices(hass: HomeAssistant) -> list[tuple[str, list[tuple[str, str]]]]:
    """Return (dashboard, [(view_path, view_title), ...]) for writable dashboards.

    Only Lovelace dashboards that Home Assistant can write to are offered. The
    default dashboard is exposed as "lovelace"; YAML-mode dashboards are skipped
    because the installer cannot save into them.
    """
    lovelace = hass.data.get("lovelace")
    dashboards = getattr(lovelace, "dashboards", None) or {}
    yaml_dashboards = getattr(lovelace, "yaml_dashboards", None) or {}

    result: list[tuple[str, list[tuple[str, str]]]] = []
    for url_path in sorted(dashboards, key=lambda key: str(key)):
        if url_path in yaml_dashboards:
            continue
        key = url_path or "lovelace"
        config_obj = dashboards[url_path]
        try:
            conf = await config_obj.async_load(force=False)
        except Exception:  # noqa: BLE001 - a broken dashboard must not block the flow
            conf = None

        views: list[tuple[str, str]] = []
        if isinstance(conf, dict):
            for view in conf.get("views") or []:
                if isinstance(view, dict) and view.get("path"):
                    views.append(
                        (str(view["path"]), str(view.get("title") or view["path"]))
                    )
        result.append((key, views))
    return result


async def _schema(hass: HomeAssistant, values: dict | None = None) -> vol.Schema:
    """Build the form with click lists populated from the live Lovelace setup."""
    values = {**DEFAULTS, **(values or {})}
    choices = await _async_lovelace_choices(hass)

    beheer_options: list[dict[str, str]] = []
    dashboard_options: list[dict[str, str]] = [
        {"value": SAME_DASHBOARD, "label": "Zelfde als beheer-view"}
    ]
    navigation_options: list[dict[str, str]] = [
        {"value": NO_NAVIGATION, "label": "Geen (verborgen ToDa-view)"}
    ]

    for dashboard, views in choices:
        dashboard_options.append({"value": dashboard, "label": dashboard})
        navigation_options.append({"value": f"/{dashboard}", "label": f"/{dashboard}"})
        for view_path, view_title in views:
            beheer_options.append(
                {
                    "value": f"{dashboard}/{view_path}",
                    "label": f"{dashboard} / {view_title}",
                }
            )

    def _add_current(options: list[dict[str, str]], current: str) -> None:
        """Keep a stored value selectable even if its dashboard no longer exists."""
        if current and current not in {option["value"] for option in options}:
            options.insert(0, {"value": current, "label": f"{current} (huidig)"})

    beheer_default = (values.get("beheer_view") or "").strip()
    dashboard_default = (values.get("hidden_dashboard") or "").strip() or SAME_DASHBOARD
    navigation_default = (values.get("navigation_path") or "").strip() or NO_NAVIGATION

    _add_current(beheer_options, beheer_default)
    _add_current(dashboard_options, (values.get("hidden_dashboard") or "").strip())
    _add_current(navigation_options, (values.get("navigation_path") or "").strip())

    def _select(options: list[dict[str, str]]) -> selector.SelectSelector:
        return selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=options,
                mode=selector.SelectSelectorMode.DROPDOWN,
                custom_value=True,
            )
        )

    return vol.Schema(
        {
            vol.Optional("beheer_view", default=beheer_default): _select(beheer_options),
            vol.Optional("hidden_dashboard", default=dashboard_default): _select(
                dashboard_options
            ),
            vol.Optional("hidden_view", default=values.get("hidden_view") or "ToDa"): selector.TextSelector(),
            vol.Optional(
                "hidden_view_title", default=values.get("hidden_view_title") or "ToDa"
            ): selector.TextSelector(),
            vol.Optional("navigation_path", default=navigation_default): _select(
                navigation_options
            ),
        }
    )


def _normalize(user_input: dict[str, Any] | None) -> dict:
    """Turn selector values back into the stored internal values."""
    raw = user_input or {}
    hidden_dashboard = (raw.get("hidden_dashboard") or "").strip()
    if hidden_dashboard == SAME_DASHBOARD:
        hidden_dashboard = ""
    navigation_path = (raw.get("navigation_path") or "").strip()
    if navigation_path == NO_NAVIGATION:
        navigation_path = ""
    return {
        "beheer_view": (raw.get("beheer_view") or "").strip(),
        "hidden_dashboard": hidden_dashboard,
        "hidden_view": (raw.get("hidden_view") or "").strip() or "ToDa",
        "hidden_view_title": (raw.get("hidden_view_title") or "").strip() or "ToDa",
        "navigation_path": navigation_path,
    }


def _valid_beheer_view(values: dict) -> bool:
    raw = values.get("beheer_view") or ""
    if "/" not in raw:
        return False
    dashboard, view = raw.split("/", 1)
    return bool(dashboard.strip()) and bool(view.strip())


class ThermostatenManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ToDa."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            data = _normalize(user_input)
            if _valid_beheer_view(data):
                # Install straight away: no separate button/Developer Tools step.
                await async_try_install_dashboard(self.hass, data)
                return self.async_create_entry(
                    title="Thermostat Manager",
                    data={"entities": [], **data},
                )
            errors["beheer_view"] = "invalid_beheer_view"

        return self.async_show_form(
            step_id="user",
            data_schema=await _schema(self.hass, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ThermostatenManagerOptionsFlow()


class ThermostatenManagerOptionsFlow(config_entries.OptionsFlow):
    """Edit dashboard install settings after setup."""

    async def async_step_init(self, user_input=None):
        errors = {}
        current = {**(self.config_entry.data or {}), **(self.config_entry.options or {})}
        if user_input is not None:
            options = _normalize(user_input)
            if _valid_beheer_view(options):
                await async_try_install_dashboard(self.hass, {**current, **options})
                return self.async_create_entry(title="", data=options)
            errors["beheer_view"] = "invalid_beheer_view"

        return self.async_show_form(
            step_id="init",
            data_schema=await _schema(
                self.hass, user_input if user_input is not None else current
            ),
            errors=errors,
        )

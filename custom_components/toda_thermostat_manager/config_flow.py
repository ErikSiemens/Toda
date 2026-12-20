"""Config flow for Thermostaten Manager (ToDa)."""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import DOMAIN

DEFAULTS = {
    "beheer_view": "",
    "hidden_dashboard": "",
    "hidden_view": "ToDa",
    "hidden_view_title": "ToDa",
    "navigation_path": "",
}


def _schema(defaults: dict | None = None) -> vol.Schema:
    values = {**DEFAULTS, **(defaults or {})}
    return vol.Schema(
        {
            vol.Optional("beheer_view", default=values.get("beheer_view") or ""): selector.TextSelector(),
            vol.Optional("hidden_dashboard", default=values.get("hidden_dashboard") or ""): selector.TextSelector(),
            vol.Optional("hidden_view", default=values.get("hidden_view") or "ToDa"): selector.TextSelector(),
            vol.Optional("hidden_view_title", default=values.get("hidden_view_title") or "ToDa"): selector.TextSelector(),
            vol.Optional("navigation_path", default=values.get("navigation_path") or ""): selector.TextSelector(),
        }
    )


def _normalize(user_input: dict | None) -> dict:
    return {
        "beheer_view": ((user_input or {}).get("beheer_view") or "").strip(),
        "hidden_dashboard": ((user_input or {}).get("hidden_dashboard") or "").strip(),
        "hidden_view": ((user_input or {}).get("hidden_view") or "").strip() or "ToDa",
        "hidden_view_title": ((user_input or {}).get("hidden_view_title") or "").strip() or "ToDa",
        "navigation_path": ((user_input or {}).get("navigation_path") or "").strip(),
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
                return self.async_create_entry(
                    title="Thermostaten Manager",
                    data={"entities": [], **data},
                )
            errors["beheer_view"] = "invalid_beheer_view"

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input),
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
        if user_input is not None:
            options = _normalize(user_input)
            if _valid_beheer_view(options):
                return self.async_create_entry(title="", data=options)
            errors["beheer_view"] = "invalid_beheer_view"

        current = {**(self.config_entry.data or {}), **(self.config_entry.options or {})}
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(user_input if user_input is not None else current),
            errors=errors,
        )

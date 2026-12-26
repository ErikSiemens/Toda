"""Provide the helper entities used by the ToDa cards and integration.

Home Assistant 2026.12 no longer has a service or config flow for creating
input_* helpers. The input_* integrations do expose their EntityComponent,
though, so ToDa can register the few helpers it needs directly. Entities are
registered with fixed entity IDs and are skipped when they already exist
(from YAML or from helpers created in the UI).

This keeps the package standalone: no extra YAML file and no manual helper
creation are required.
"""

from __future__ import annotations

import logging

from homeassistant.components.input_boolean import DATA_INPUT_BOOLEAN, InputBoolean
from homeassistant.components.input_button import DATA_INPUT_BUTTON, InputButton
from homeassistant.components.input_select import DATA_INPUT_SELECT, InputSelect
from homeassistant.components.input_text import DATA_INPUT_TEXT, InputText
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# The keys are the part after "input_<domain>." and become the entity ID.
BOOLEAN_HELPERS = {
    "toda_actief": {"name": "ToDa Active", "icon": "mdi:thermostat", "initial": False},
    "toda_climate_add_open": {
        "name": "ToDa Climate Add Open",
        "icon": "mdi:plus-circle",
        "initial": False,
    },
    "toda_climate_remove_open": {
        "name": "ToDa Climate Remove Open",
        "icon": "mdi:minus-circle",
        "initial": False,
    },
}

SELECT_HELPERS = {
    "toda_schedule_modes": {
        "name": "ToDa Schedule Modes",
        "options": [
            "manual",
            "off",
            "schedule",
            "vacation",
            "away",
        ],
    },
    "toda_schedule_modes_actie_2": {
        "name": "ToDa Schedule Modes Action",
        "options": ["Choose", "➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate"],
    },
    "toda_schedule_modes_rename": {
        "name": "ToDa Schedule Modes Rename",
        "options": ["manual", "off", "schedule", "vacation", "away"],
    },
}

TEXT_HELPERS = {
    "toda_schedule_mode_naam_2": {
        "name": "ToDa Schedule Mode Name",
        "mode": "text",
        "min": 0,
        "max": 40,
    },
}

BUTTON_HELPERS = {
    "toda_add_schedule_mode": {"name": "ToDa Add Schedule Mode"},
    "toda_remove_schedule_mode": {"name": "ToDa Remove Schedule Mode"},
    "toda_rename_schedule_mode": {"name": "ToDa Rename Schedule Mode"},
    "toda_duplicate_schedule_mode": {"name": "ToDa Duplicate Schedule Mode"},
}


async def async_ensure_helpers(hass: HomeAssistant) -> list[str]:
    """Register missing ToDa helpers and return the created entity IDs."""
    created: list[str] = []

    groups = (
        ("input_boolean", DATA_INPUT_BOOLEAN, InputBoolean, BOOLEAN_HELPERS),
        ("input_select", DATA_INPUT_SELECT, InputSelect, SELECT_HELPERS),
        ("input_text", DATA_INPUT_TEXT, InputText, TEXT_HELPERS),
        ("input_button", DATA_INPUT_BUTTON, InputButton, BUTTON_HELPERS),
    )

    for domain, data_key, entity_class, definitions in groups:
        runtime = hass.data.get(data_key)
        component = getattr(runtime, "component", None)
        if component is None:
            _LOGGER.warning(
                "ToDa helpers: %s is not set up; skipping %d helper(s)",
                domain,
                len(definitions),
            )
            continue

        missing = []
        for object_id, config in definitions.items():
            entity_id = f"{domain}.{object_id}"
            if hass.states.get(entity_id) is not None:
                continue
            missing.append(entity_class.from_yaml({"id": object_id, **config}))

        if not missing:
            continue

        try:
            await component.async_add_entities(missing)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("ToDa helpers: failed to add %s entities", domain)
            continue

        created.extend(entity.entity_id for entity in missing)

    if created:
        _LOGGER.info("ToDa helpers created: %s", ", ".join(created))
    return created

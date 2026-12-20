from __future__ import annotations

from typing import Optional, Dict
from homeassistant.core import HomeAssistant


"""
Climate configuration helpers.

This module defines how temperature measurement is configured per climate
entity. It is intentionally dumb and declarative: no scheduling, no UI,
no side effects.

Other parts of the system (scheduler, editor, manager) MUST treat the
returned configuration as authoritative.
"""


# ---------------------------------------------------------------------------
# Data model (stored per climate)
# ---------------------------------------------------------------------------
#
# climate_config = {
#     "entity_id": "climate.living_room",
#
#     # Temperature sensor behaviour:
#     #
#     # - key missing        → automatic (use climate's own sensor)
#     # - value is None      → ignore temperature measurement entirely
#     # - value is entity_id → use this specific sensor
#     #
#     "temperature_sensor": Optional[str],
#
#     # Permanent temperature correction (in °C)
#     # Applied AFTER reading the sensor value.
#     #
#     # Example:
#     #   +0.5  → room feels colder than measured
#     #   -1.0  → room feels warmer than measured
#     #
#     "temperature_offset": float,
# }
#
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_TEMPERATURE_OFFSET = 0.0


# ---------------------------------------------------------------------------
# Creation helpers
# ---------------------------------------------------------------------------
def create_default_climate_config(entity_id: str) -> Dict:
    """
    Create a default climate configuration.

    No temperature_sensor key is set:
    → automatic detection will be used.
    """
    return {
        "entity_id": entity_id,
        "temperature_offset": DEFAULT_TEMPERATURE_OFFSET,
    }


# ---------------------------------------------------------------------------
# Temperature sensor resolution
# ---------------------------------------------------------------------------
def resolve_temperature_sensor(
    hass: HomeAssistant,
    climate_config: Dict,
) -> Optional[str]:
    """
    Resolve which temperature sensor should be used.

    Returns:
        - None        → no temperature measurement must be used
        - entity_id   → sensor entity_id to read temperature from

    Rules:
        1. If temperature_sensor key exists:
           - None      → explicitly disabled
           - str       → override sensor
        2. If key does not exist:
           - try to use climate's own sensor (if any)
           - otherwise return None
    """

    # Explicit configuration always wins
    if "temperature_sensor" in climate_config:
        return climate_config["temperature_sensor"]

    # Automatic mode: try climate's own sensor
    climate_entity_id = climate_config.get("entity_id")
    if not climate_entity_id:
        return None

    state = hass.states.get(climate_entity_id)
    if not state:
        return None

    # HA convention: current_temperature attribute
    if "current_temperature" in state.attributes:
        return climate_entity_id

    return None


# ---------------------------------------------------------------------------
# Temperature reading helpers
# ---------------------------------------------------------------------------
def read_temperature(
    hass: HomeAssistant,
    climate_config: Dict,
) -> Optional[float]:
    """
    Read the effective temperature for this climate.

    Steps:
        1. Resolve sensor according to config
        2. Read raw temperature
        3. Apply offset
    """

    sensor = resolve_temperature_sensor(hass, climate_config)
    if sensor is None:
        return None

    # Climate entity itself
    if sensor.startswith("climate."):
        state = hass.states.get(sensor)
        if not state:
            return None
        raw = state.attributes.get("current_temperature")
    else:
        # Regular sensor entity
        state = hass.states.get(sensor)
        if not state:
            return None
        try:
            raw = float(state.state)
        except (ValueError, TypeError):
            return None

    if raw is None:
        return None

    offset = climate_config.get("temperature_offset", DEFAULT_TEMPERATURE_OFFSET)
    return raw + offset


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def validate_climate_config(climate_config: Dict) -> None:
    """
    Validate a climate configuration dict.

    Raises ValueError if configuration is invalid.
    """

    if "entity_id" not in climate_config:
        raise ValueError("climate_config missing entity_id")

    if "temperature_sensor" in climate_config:
        sensor = climate_config["temperature_sensor"]
        if sensor is not None and not isinstance(sensor, str):
            raise ValueError("temperature_sensor must be None or str")

    if "temperature_offset" in climate_config:
        try:
            float(climate_config["temperature_offset"])
        except (ValueError, TypeError):
            raise ValueError("temperature_offset must be a number")

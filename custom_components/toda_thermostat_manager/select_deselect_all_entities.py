from __future__ import annotations

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN

SELECTED_SENSOR = "sensor.toda_selected_climates"


def register_select_deselect_all_services(hass: HomeAssistant) -> None:
    """
    Registreert de bulk-selectie services:

    - add_all_climates     -> alle climate-entiteiten toevoegen
    - remove_all_climates  -> alle geselecteerde climate-entiteiten verwijderen

    De services delegeren naar de bestaande per-entiteit services uit
    selector.py, zodat de selectie-/schedulerlogica niet gedupliceerd wordt.
    """

    def _selected() -> set[str]:
        state = hass.states.get(SELECTED_SENSOR)
        if not state:
            return set()
        return set(state.attributes.get("entities") or [])

    async def _call(service: str, climate: str) -> None:
        await hass.services.async_call(
            DOMAIN,
            service,
            {"entity_id": climate},
            blocking=True,
        )

    async def service_add_all_climates(call: ServiceCall) -> None:
        selected = _selected()
        for climate in sorted(hass.states.async_entity_ids("climate")):
            if climate in selected:
                continue
            await _call("add_climate", climate)

    async def service_remove_all_climates(call: ServiceCall) -> None:
        for climate in sorted(_selected()):
            await _call("remove_climate", climate)

    hass.services.async_register(DOMAIN, "add_all_climates", service_add_all_climates)
    hass.services.async_register(DOMAIN, "remove_all_climates", service_remove_all_climates)

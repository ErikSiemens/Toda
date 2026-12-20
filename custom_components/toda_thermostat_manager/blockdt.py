from __future__ import annotations

import logging
from copy import deepcopy
from homeassistant.core import HomeAssistant, ServiceCall
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class BlockDT:
    """Design-time editor RAM buffer"""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self.active = False
        self.index = None
        self.block = None
        self.climate = None
        self.states = {}
        self.modes = {}
        self.meta = {}
        self.config = {}
        self.dirty = False

    # -------------------------------------------------
    # OPEN / SELECT BLOCK  → vult RAM + LIVE sensor
    # -------------------------------------------------
    def select_block(
        self,
        climate: str,
        index: int,
        block: dict,
        states: dict,
        modes: dict,
        meta: dict,
        config: dict,
    ):
        self.active = True
        self.index = index
        self.climate = climate
        self.block = deepcopy(block)
        self.states = deepcopy(states) if states else {}
        self.modes = deepcopy(modes) if modes else {}
        self.meta = deepcopy(meta) if meta else {}
        self.config = deepcopy(config) if config else {}
        self.dirty = False

        # Zorg dat de schedule-view actief is zodat de blok-editor zichtbaar wordt.
        self.hass.states.async_set("sensor.toda_view_mode", "schedule", {})
        self._push_live()

    # -------------------------------------------------
    # SAVE  → publiceert naar BUFFER sensor
    # -------------------------------------------------
    def save(self):
        if not self.active:
            _LOGGER.error("BLOCKDT SAVE: not active")
            return

        payload = {
            "active": True,
            "index": self.index,
            "block": self.block,
            "climate": self.climate,
            "states": self.states,
            "dirty": False,
            "source": "blockdt_save",
        }

        # 🔵 transport sensor
        self.hass.states.async_set(
            "sensor.toda_blockdt_buffer",
            "ready",
            payload,
        )

        _LOGGER.error("BLOCKDT SAVE → BUFFER SENSOR")

        # 🔵 start write service
        self.hass.loop.create_task(
            self.hass.services.async_call(
                DOMAIN,
                "blockdt_write_buffer",
                {},
                blocking=False,
            )
        )

        # Sluit blok-editor na opslaan; schedule-editor blijft actief.
        self.active = False
        self.index = None
        self.block = None
        self.climate = None
        self.states = {}
        self.modes = {}
        self.meta = {}
        self.config = {}
        self.dirty = False
        self._push_live()

    # -------------------------------------------------
    # CANCEL
    # -------------------------------------------------
    def cancel(self):
        self.active = False
        self.index = None
        self.block = None
        self.climate = None
        self.states = {}
        self.modes = {}
        self.meta = {}
        self.config = {}
        self.dirty = False

        self._push_live()

    # -------------------------------------------------
    # 🟢 LIVE SENSOR (RAM VIEW)
    # -------------------------------------------------
    def _push_live(self):
        payload = {
            "active": self.active,
            "index": self.index,
            "block": deepcopy(self.block) if self.block else None,
            "climate": self.climate,
            "states": deepcopy(self.states),
            "modes": deepcopy(self.modes),
            "meta": deepcopy(self.meta),
            "config": deepcopy(self.config),
            "dirty": self.dirty,
            "source": "blockdt_live",
        }

        self.hass.states.async_set(
            "sensor.toda_blockdt_live",
            "active" if self.active else "inactive",
            payload,
        )


# -------------------------------------------------
# SERVICES
# -------------------------------------------------
def _modes_from_climate_state(state) -> dict:
    """Bepaal beschikbare modes op basis van de doel-climate (live HA attributes)."""
    if not state:
        return {}

    attributes = state.attributes or {}
    modes: dict = {}

    if attributes.get("hvac_modes"):
        options = list(attributes["hvac_modes"])
        modes["hvac_mode"] = {
            "options": options,
            "current": state.state,
        }

    for mode in ("fan_mode", "swing_mode", "preset_mode"):
        key = f"{mode}s"
        if attributes.get(key):
            modes[mode] = {
                "options": attributes[key],
                "current": attributes.get(mode),
            }

    return modes


def register_blockdt_services(
    hass: HomeAssistant,
    data: dict,
):
    _LOGGER.error("BLOCKDT register_blockdt_services AANGEROEPEN")

    blockdt = BlockDT(hass)
    data["blockdt"] = blockdt

    # -------------------------------------------------
    # OPEN BLOCK
    # -------------------------------------------------
    async def open_block(call: ServiceCall):
        climate = call.data.get("climate")
        index = call.data.get("index")

        if climate is None or index is None:
            return

        editor_state = hass.states.get("sensor.toda_editor_state")
        if not editor_state:
            return

        attr = editor_state.attributes or {}

        blocks = attr.get("blocks", [])
        meta = attr.get("meta", {})
        config = attr.get("config", {})

        # Modes altijd bepalen op basis van de geopende (doel-)climate,
        # zodat een radiator/vloer geen fan/swing van een andere entiteit toont.
        climate_state = hass.states.get(climate)
        modes = _modes_from_climate_state(climate_state)
        if not modes:
            # fallback: behoud editor-state modes als climate-attributen ontbreken
            modes = attr.get("modes", {})

        if not isinstance(blocks, list):
            return

        if index < 0 or index >= len(blocks):
            return

        block = deepcopy(blocks[index])
        states = deepcopy(block.get("states", {}))

        blockdt.select_block(
            climate=climate,
            index=index,
            block=block,
            states=states,
            modes=modes,
            meta=meta,
            config=config,
        )

    # -------------------------------------------------
    # SAVE
    # -------------------------------------------------
    async def save(call: ServiceCall):
        blockdt.save()

    # -------------------------------------------------
    # CANCEL
    # -------------------------------------------------
    async def cancel(call: ServiceCall):
        blockdt.cancel()

    hass.services.async_register(DOMAIN, "blockdt_open", open_block)
    hass.services.async_register(DOMAIN, "blockdt_save", save)
    hass.services.async_register(DOMAIN, "blockdt_cancel", cancel)

    return blockdt
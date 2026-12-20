from __future__ import annotations

import logging
from copy import deepcopy

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


class ScheduleDT:
    """Design-time schedule editor RAM buffer (analogous to BlockDT).

    Houdt een werkkopie per climate vast zodat kopieën naar andere entiteiten
    pas bij Save worden gecommit en bij Cancel/Close kunnen worden teruggedraaid.
    """

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self.active = False
        self.climate: str | None = None  # primaire geselecteerde climate
        self.working: dict[str, dict] = {}   # climate -> climate_data
        self.snapshot: dict[str, dict] = {}  # climate -> climate_data (na laatste blok-apply)
        self.dirty = False

    def _push_live(self):
        self.hass.states.async_set(
            "sensor.toda_scheduledt_live",
            "active" if self.active else "inactive",
            {
                "active": self.active,
                "climate": self.climate,
                "dirty": self.dirty,
                "has_snapshot": bool(self.snapshot),
                "climates": list(self.working.keys()),
                "source": "scheduledt_live",
            },
        )

    def open(self, climate: str, climate_data: dict):
        """Open buffer voor primaire climate. Reset buffer (nieuwe sessie)."""
        self.active = True
        self.climate = climate
        self.working = {climate: deepcopy(climate_data)}
        self.snapshot = {climate: deepcopy(climate_data)}
        self.dirty = False
        self._push_live()
        _LOGGER.warning("SCHEDULEDT OPEN climate=%s", climate)

    def ensure(self, climate: str, climate_data: dict):
        """Zorg dat primaire climate actief is; behoud bestaande bufferinhoud."""
        if not self.active or not self.working:
            self.open(climate, climate_data)
            return
        if self.climate != climate:
            # wissel primaire climate, maar behoud werkkopieen (cross-entity copy)
            self.climate = climate
        if climate not in self.working:
            self.working[climate] = deepcopy(climate_data)
        if climate not in self.snapshot:
            self.snapshot[climate] = deepcopy(climate_data)
        self._push_live()

    def ensure_climate(self, climate: str, climate_data: dict):
        """Zorg dat climate in werkkopie bestaat (voor multi-entity copy)."""
        if not self.active:
            self.open(self.climate or climate, climate_data)
        if climate not in self.working:
            self.working[climate] = deepcopy(climate_data)
        if climate not in self.snapshot:
            # baseline = store-staat op moment van eerste aanraking (zodat cancel copy kan terugrollen)
            self.snapshot[climate] = deepcopy(climate_data)

    def get_climate_data(self, climate: str) -> dict | None:
        if not self.active:
            return None
        data = self.working.get(climate)
        return data

    def get_day_blocks(self, climate: str, day: str) -> list | None:
        cdata = self.get_climate_data(climate)
        if not cdata:
            return None
        blocks = (cdata.get("schedule") or {}).get(day)
        return deepcopy(blocks) if blocks is not None else None

    def set_day_blocks(self, climate: str, day: str, blocks: list, *, snapshot: bool = False):
        if not self.active:
            return False
        cdata = self.working.get(climate)
        if cdata is None:
            return False
        cdata.setdefault("schedule", {})[day] = deepcopy(blocks)
        self.dirty = True
        if snapshot:
            # snapshot van VOLLEDIGE buffer (alle climates) na blok-apply
            self.snapshot = deepcopy(self.working)
        self._push_live()
        return True

    def replace_schedule(self, climate: str, schedule: dict, *, snapshot: bool = False):
        if not self.active:
            return False
        cdata = self.working.get(climate)
        if cdata is None:
            return False
        cdata["schedule"] = deepcopy(schedule)
        self.dirty = True
        if snapshot:
            self.snapshot = deepcopy(self.working)
        self._push_live()
        return True

    def cancel_copy(self):
        """Annuleren: undo copy day/entity changes, keep block-editor changes."""
        if not self.active or not self.snapshot:
            _LOGGER.warning("SCHEDULEDT CANCEL: no active snapshot")
            return False
        self.working = deepcopy(self.snapshot)
        self.dirty = True
        self._push_live()
        _LOGGER.warning("SCHEDULEDT CANCEL (restore snapshot) climate=%s", self.climate)
        return True

    def close_discard(self):
        """Sluiten: discard everything."""
        climate = self.climate
        self.active = False
        self.climate = None
        self.working = {}
        self.snapshot = {}
        self.dirty = False
        self._push_live()
        _LOGGER.warning("SCHEDULEDT CLOSE/DISCARD climate=%s", climate)

    def commit_payloads(self) -> dict[str, dict]:
        """Alle gewijzigde climate-werkkopieen voor commit naar store."""
        if not self.active or not self.working:
            return {}
        return {k: deepcopy(v) for k, v in self.working.items()}

# -------------------------------------------------
# IMPORTS
# -------------------------------------------------
from __future__ import annotations
from copy import deepcopy
from datetime import timedelta
import logging

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN, beheer_view_from_config
from .scheduler import async_start_scheduler

# externe modules LAAT importeren (na standaard imports)
from . import selector
from . import select_deselect_all_entities
#from .editor import register_editor_services
from . import editor
from . import climates_days
from . import climates_entities
from . import scheduledt
#from .blockdt import register_blockdt_services
from . import blockdt
from .services import async_register_services

# -------------------------------------------------
# PLATFORMS
# -------------------------------------------------
PLATFORMS = [
    Platform.SENSOR,
    Platform.NUMBER,
    Platform.TIME,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
]

# -------------------------------------------------
# STORAGE KEYS
# -------------------------------------------------
STORE_VERSION = 2
CLIMATE_STORE_KEY = f"{DOMAIN}.toda_climates_store"
ACTIVE_STORE_KEY = f"{DOMAIN}.active_climate"
AUTOSAVE_INTERVAL = timedelta(minutes=10)

RUNTIME_MODE_SELECT = "input_select.toda_schedule_modes"
BEWERKMODUS_SENSOR = "sensor.toda_bewerkmodus"
ACTION_OPTIONS = ["➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate"]
PROTECTED_MODES = {"manual", "off", "vacation"}
HEO_GATE_DEFAULT_ENTITY = "binary_sensor.heo_write_allowed"
MODE_NOISE = {"Choose", "unknown", "unavailable", ""}

# -------------------------------------------------
# LOGGER
# -------------------------------------------------
_LOGGER = logging.getLogger(__name__)


# -------------------------------------------------
# SETUP
# -------------------------------------------------
async def async_setup(hass: HomeAssistant, config: dict):
    hass.data.setdefault(DOMAIN, {})
    return True

#async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    _LOGGER.error("TODA async_setup_entry STARTED")
    
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(entry.entry_id, {})
    data = hass.data[DOMAIN][entry.entry_id]
#    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    from .helper_entities import async_ensure_helpers

    await async_ensure_helpers(hass)

    # -------------------------------------------------
    # UI STATE (VUILE DATA)
    # -------------------------------------------------
    ui = data.setdefault("ui", {})
    ui.setdefault("selected_climate_weekvw", None)
    ui.setdefault("selected_climate_editor", None)
    ui.setdefault("selected_day", None)
    ui.setdefault("selected_block_index", -1)
    ui.setdefault("editor_open", False)
    # Dashboard-visibility schakelaar: "week" of "schedule"
    hass.states.async_set("sensor.toda_view_mode", "week", {})
    ui.setdefault("bewerkmodus", False)
    ui.setdefault("edit_mode", None)
    # HEO-koppeling (standalone default uit)
    ui.setdefault("heo_koppeling", False)
    ui.setdefault("heo_gate", False)
    ui.setdefault("heo_gate_entity", HEO_GATE_DEFAULT_ENTITY)

    # -------------------------------------------------
    # RUNTIME DATA — SCHEDULE MODEL
    # -------------------------------------------------
    data.setdefault("climate_schedules", {})
    data.setdefault("active_climate_schedule", "default")
    data.setdefault("schedule_modes", ["manual", "off", "schedule", "vacation", "away"])

    # CARD VIEWer (VUILE DATA)
    data.setdefault("climates", {})

    # -------------------------------------------------
    # FLAGS
    # -------------------------------------------------
    data.setdefault("_dirty", False)
    data.setdefault("_saving", False)

    # -------------------------------------------------
    # STORES
    # -------------------------------------------------
    climate_store = Store(hass, STORE_VERSION, CLIMATE_STORE_KEY)
#    active_store = Store(hass, STORE_VERSION, ACTIVE_STORE_KEY)

    # -------------------------------------------------
    # HELPERS
    # -------------------------------------------------
    def _default_week():
        def new_block():
            return {"start": "00:00", "end": "24:00", "temperature": 12}
        return {
            "monday": [new_block()],
            "tuesday": [new_block()],
            "wednesday": [new_block()],
            "thursday": [new_block()],
            "friday": [new_block()],
            "saturday": [new_block()],
            "sunday": [new_block()],
        }

    def _clean_mode_name(mode: str | None) -> str | None:
        if not mode or not isinstance(mode, str):
            return None
        mode = mode.strip()
        if not mode or mode in ACTION_OPTIONS or mode in MODE_NOISE:
            return None
        return mode

    def _runtime_mode() -> str | None:
        state = hass.states.get(RUNTIME_MODE_SELECT)
        mode = _clean_mode_name(state.state if state else None)
        if mode:
            return mode
        root = data.get("climate_schedules", {}).get(
            data.get("active_climate_schedule", "default"), {}
        )
        return _clean_mode_name(root.get("active_runtime_mode"))

    def _edit_mode() -> str | None:
        if ui.get("bewerkmodus"):
            mode = _clean_mode_name(ui.get("edit_mode"))
            if mode:
                return mode
        return _runtime_mode()

    def _ensure_active_schedule():
        key = data.setdefault("active_climate_schedule", "default")
        schedules = data.setdefault("climate_schedules", {})
        if key not in schedules or not isinstance(schedules.get(key), dict):
            schedules[key] = {"active_runtime_mode": "manual", "modes": {}}
        root = schedules[key]
        root.setdefault("modes", {})
        root.setdefault("active_runtime_mode", "manual")
        # legacy keys kept so older helpers never crash
        root.setdefault("climates", {})
        root.setdefault("active_climates_by_mode", {})
        root.setdefault("active_climates_for_scheduler", {})
        return root

    def _schedule_root() -> dict:
        return _ensure_active_schedule()

    def _ensure_mode_package(mode: str | None, *, create: bool = True):
        mode = _clean_mode_name(mode)
        if not mode:
            return None
        root = _schedule_root()
        modes = root.setdefault("modes", {})
        if mode not in modes:
            if not create:
                return None
            modes[mode] = {"active_climates": {}, "climates": {}}
        pkg = modes[mode]
        if not isinstance(pkg, dict):
            pkg = {"active_climates": {}, "climates": {}}
            modes[mode] = pkg
        pkg.setdefault("active_climates", {})
        pkg.setdefault("climates", {})
        return pkg

    def _ensure_mode_packages_for_known_modes():
        for mode in data.get("schedule_modes", []):
            _ensure_mode_package(mode, create=True)

    def _schedule():
        """Pakketje van de huidige bewerkmodus (runtime als bewerkmodus uit staat)."""
        mode = _edit_mode() or _runtime_mode()
        if not mode:
            modes = data.get("schedule_modes") or []
            mode = modes[0] if modes else "manual"
        pkg = _ensure_mode_package(mode, create=True)
        if pkg is None:
            pkg = {"active_climates": {}, "climates": {}}
        return pkg

    def _schedule_for_mode(mode: str | None, *, create: bool = True):
        return _ensure_mode_package(mode, create=create)

    def _publish_bewerkmodus_sensor():
        hass.states.async_set(
            BEWERKMODUS_SENSOR,
            "on" if ui.get("bewerkmodus") else "off",
            {
                "active": bool(ui.get("bewerkmodus")),
                "runtime_mode": _runtime_mode(),
                "edit_mode": _edit_mode(),
                "schedule_modes": list(data.get("schedule_modes", [])),
                "friendly_name": "ToDa Edit Mode",
            },
        )

    def _heo_gate_entity() -> str:
        ent = ui.get("heo_gate_entity")
        return ent if isinstance(ent, str) and ent else HEO_GATE_DEFAULT_ENTITY

    def _publish_heo_sensor():
        payload = {
            "heo_koppeling": bool(ui.get("heo_koppeling")),
            "heo_gate": bool(ui.get("heo_gate")),
            "heo_gate_entity": _heo_gate_entity(),
            "runtime_mode": _runtime_mode(),
            "friendly_name": "ToDa HEO",
        }
        hass.states.async_set(
            "sensor.toda_heo",
            "on" if ui.get("heo_koppeling") or ui.get("heo_gate") else "off",
            payload,
        )
    # -------------------------------------------------
    # BLOCKDT SENSOR PUSH (TRANSPORT)
    # -------------------------------------------------
 #   def _push_blockdt_sensor(payload: dict):
 #       """
 #       Transportlaag:
 #       publiceert BlockDT state naar HA sensor
 #       """
 #       hass.states.async_set(
 #           "sensor.toda_block_dt",
 #           "active" if payload.get("active") else "inactive",
 #           payload,
 #       )
   
     
    # -------------------------------------------------
    # EDITOR BUILDER
    # -------------------------------------------------

    def _build_editor_model(raw: dict, hass: HomeAssistant):
        climate_entity = raw["climate"]
        states = raw.get("states", {})
        config = raw.get("config", {})
        raw_blocks = raw.get("blocks", [])

        blocks = []
        for b in raw_blocks:
            blocks.append({
                "start": b.get("start"),
                "end": b.get("end"),
                "temperature": b.get("temperature"),
                # ⬇️ STATES PER BLOK (BELANGRIJK)
                "states": deepcopy(b.get("states", {}))
            })

        state = hass.states.get(climate_entity)
        if not state:
            return None

        attributes = state.attributes or {}

        editor = {
            "meta": {
                "climate": climate_entity,
                "day": raw["day"],
                "friendly_name": attributes.get("friendly_name"),
            },

            "temperature": {
                "current": attributes.get("current_temperature"),
                "target": attributes.get("temperature"),
                "min": attributes.get("min_temp"),
                "max": attributes.get("max_temp"),
                "step": attributes.get("target_temp_step", 0.5),
            },

            "modes": {},
            "blocks": blocks,
        }

        dynamic_keys = {
            "hvac_modes": "hvac_mode",
            "fan_modes": "fan_mode",
            "swing_modes": "swing_mode",
            "preset_modes": "preset_mode",
        }

        for attr_key, state_key in dynamic_keys.items():
            options = attributes.get(attr_key)
            if options:
                options = list(options)
                if state_key == "hvac_mode" and "off" not in options:
                    options = ["off"] + options
                editor["modes"][state_key] = {
                    "options": options,
                    "current": state.attributes.get(state_key),
                }

        return editor


#    async def _publish_editor_sensors(hass: HomeAssistant, editor: dict):
#        if not editor:
#            return
#
#        base = "sensor.toda_editor"
#
#        hass.states.async_set(
#            f"{base}_meta",
#            editor["meta"]["climate"],
#            editor["meta"]
#        )
#
#       hass.states.async_set(
#            f"{base}_temperature",
#            editor["temperature"]["current"],
#            editor["temperature"]
#        )
#
#        for mode, data in editor["modes"].items():
#            hass.states.async_set(
#                f"{base}_{mode}",
#                data["current"],
#                data
#            )
#
#        hass.states.async_set(
#            f"{base}_blocks",
#            len(editor["blocks"]),
#            {"blocks": editor["blocks"]}
#        )
#
#
#
    # -------------------------------------------------
    # SNAPSHOT — ALLE CLIMATE STATES (CAPABILITY GEDREVEN)
    # -------------------------------------------------
    def _snapshot_climate_states(
        climate_entity: str,
        previous: dict | None = None,
    ) -> dict:
        state = hass.states.get(climate_entity)
        if not state:
            return previous or {}

        attrs = dict(state.attributes)
        previous = previous or {}

        prev_initial = previous.get("initial", {})
        prev_backup = previous.get("backup", {})

        # -------------------------------------------------
        # Capabilities bepalen
        # -------------------------------------------------
        capabilities: dict[str, dict] = {}

        for attr, value in attrs.items():
            if attr.endswith("_modes") and isinstance(value, list):
                key = attr[:-6]
                capabilities[key] = {
                    "type": "enum",
                    "options": value,
                }

            if attr.startswith("min_"):
                base = attr[4:]
                max_key = f"max_{base}"
                if max_key in attrs:
                    capabilities[base] = {
                        "type": "number",
                        "min": attrs.get(attr),
                        "max": attrs.get(max_key),
                        "step": attrs.get("target_temp_step"),
                    }

        # -------------------------------------------------
        # Initial values + herstel uit backup
        # -------------------------------------------------
        initial: dict[str, object] = {}
        backup: dict[str, object] = dict(prev_backup)

        for key in capabilities:
            if key in attrs:
                value = attrs.get(key)

                if value is None and key in backup:
                    value = backup.pop(key)

                initial[key] = value

        # -------------------------------------------------
        # Verdwijnen van states → backup
        # -------------------------------------------------
        for key, old_value in prev_initial.items():
            if key in capabilities:
                continue

            if old_value is not None:
                backup[key] = old_value

        return {
            "state": state.state,
            "attributes": attrs,
            "capabilities": capabilities,
            "initial": initial,
            "backup": backup,
        }

        return {
            "state": state.state,
            "attributes": attrs,
            "capabilities": capabilities,
            "initial": initial,
            "backup": backup,
        }

    # -------------------------------------------------
    # EDITOR STATE BUILDER  ← HIER TOEVOEGEN
    # -------------------------------------------------
#    def _build_editor_state(raw: dict) -> dict:
#        """
#        Bouwt een dynamisch editor-model op basis van capabilities.
#        Volledig zelflerend: geen hardcoded hvac/fan/swing/temp namen.
#        """
#
#        states = raw.get("states") or {}
#        capabilities = states.get("capabilities") or {}
#        initial = states.get("initial") or {}
#        backup = states.get("backup") or {}
#
#        editor = {
#            "climate": raw.get("climate"),
#            "day": raw.get("day"),
#            "blocks": raw.get("blocks", []),
#            "controls": {},   # dynamisch gegenereerde UI controls
#            "meta": {
#                "entity": raw.get("climate"),
#                "source": "toda_editor",
#            }
#        }
#
#        for key, cap in capabilities.items():
#            ctype = cap.get("type")
#
#            control = {
#                "key": key,
#                "type": ctype,
#                "value": initial.get(key),
#                "backup": backup.get(key),
#            }
#
#            # enum (dropdowns)
#            if ctype == "enum":
#                control["options"] = cap.get("options", [])
#
#            # number (sliders, steps, etc)
#            elif ctype == "number":
#                control["min"] = cap.get("min")
#                control["max"] = cap.get("max")
#                control["step"] = cap.get("step")
#
#            # fallback / future-proof
#            else:
#                control["raw"] = cap
#
#            editor["controls"][key] = control
#
#        return editor

    # -------------------------------------------------
    # CARD VIEWer SYNC
    # -------------------------------------------------
    def _sync_climates_view():
        schedule = _schedule()
        ui_climates = {}
        active = schedule.get("active_climates", {})
        for climate in schedule.get("climates", {}):
            ui_climates[climate] = {
                "entity": climate,
                "active": bool(active.get(climate, False)),
            }
        data["climates"] = ui_climates





    # -------------------------------------------------
    # SELECTOR CONTEXT SENSOR  (NIEUW)
    # -------------------------------------------------
    async def _publish_selector_context(climate: str):
        schedule = _schedule()
        cdata = schedule["climates"].get(climate)
        if not cdata:
            return

        state = hass.states.get(climate)
        if not state:
            return

        attrs = state.attributes or {}

        capabilities: dict[str, dict] = {}
        for attr, value in attrs.items():
            if attr.endswith("_modes") and isinstance(value, list):
                key = attr[:-6]
                capabilities[key] = {"type": "enum", "options": value}

            if attr.startswith("min_"):
                base = attr[4:]
                max_key = f"max_{base}"
                if max_key in attrs:
                    capabilities[base] = {
                        "type": "number",
                        "min": attrs.get(attr),
                        "max": attrs.get(max_key),
                        "step": attrs.get("target_temp_step"),
                    }

        payload = {
            "climate": climate,
            "friendly_name": attrs.get("friendly_name"),
            "min_temp": attrs.get("min_temp"),
            "max_temp": attrs.get("max_temp"),
            "step": attrs.get("target_temp_step", 0.5),
            "capabilities": deepcopy(capabilities),
            "config": deepcopy(cdata.get("config", {})),
            "source": "selector_context",
        }

        hass.states.async_set(
            "sensor.toda_selector_context",
            climate,
            payload,
        )


    def _ensure_climate_runtime(climate: str, mode: str | None = None):
        pkg = _schedule_for_mode(mode, create=True) if mode else _schedule()
        if pkg is None:
            pkg = _schedule()
        cdata = pkg["climates"].setdefault(climate, {})
        cdata.setdefault("schedule", _default_week())
        cdata.setdefault("states", {})
        cdata.setdefault("config", {})
        if cdata["states"] is None:
            cdata["states"] = {}

    async def _load_store():
        stored = await climate_store.async_load() or {}
        if stored.get("_model") == "per_mode_v1":
            return stored
        # approved test-reset: rebuild the store as per-mode packages (backup exists)
        modes = [
            m for m in (stored.get("schedule_modes") or ["manual", "off", "schedule", "vacation", "away"])
            if _clean_mode_name(m)
        ]
        if not modes:
            modes = ["manual", "off", "schedule", "vacation", "away"]
        sm = hass.states.get(RUNTIME_MODE_SELECT)
        runtime = _clean_mode_name(sm.state if sm else None) or modes[0]
        root = {"active_runtime_mode": runtime, "modes": {}}
        for mode in modes:
            root["modes"][mode] = {"active_climates": {}, "climates": {}}
        _LOGGER.warning(
            "ToDa: store migrated to per_mode_v1 (runtime=%s, modes=%s)",
            runtime,
            modes,
        )
        return {
            "_model": "per_mode_v1",
            "climate_schedules": {"default": root},
            "active_climate_schedule": "default",
            "schedule_modes": modes,
        }

    async def _save_store():
        root = _schedule_root()
        if not root.get("active_runtime_mode"):
            root["active_runtime_mode"] = _runtime_mode() or "manual"
        await climate_store.async_save({
            "_model": "per_mode_v1",
            "climate_schedules": data["climate_schedules"],
            "active_climate_schedule": data["active_climate_schedule"],
            "schedule_modes": data.get("schedule_modes", ["manual", "off", "schedule", "vacation", "away"]),
        })

    def _mark_dirty():
        data["_dirty"] = True

    async def _update_active_sensor(climate: str | None = None):
        schedule = _schedule()
        climates_to_update = [climate] if climate else list(schedule["climates"].keys())

        for c in climates_to_update:
            _ensure_climate_runtime(c)
            cdata = schedule["climates"].get(c, {})

            prev = cdata.get("states")
            snap = _snapshot_climate_states(c, previous=prev)
            if snap:
                cdata["states"] = snap

            hass.states.async_set(
                "sensor.toda_active_climate",
                c,
                {
                    "climate": c,
                    "data": deepcopy(cdata),
                    "unit_of_measurement": "°C",
                },
            )
        
    async def _flush_store(force=False):
        if data["_saving"]:
            return
        if not data["_dirty"] and not force:
            return

        data["_saving"] = True
        data["_dirty"] = False
        try:
            for root in data.get("climate_schedules", {}).values():
                if not isinstance(root, dict):
                    continue
                for pkg in (root.get("modes") or {}).values():
                    for climate_entity, climate_data in (pkg.get("climates") or {}).items():
                        state = hass.states.get(climate_entity)
                        if not state:
                            continue
                        min_temp = state.attributes.get("min_temp")
                        if min_temp is None:
                            continue
                        for blocks in (climate_data.get("schedule") or {}).values():
                            for block in blocks:
                                if block.get("temperature", 12) < min_temp:
                                    block["temperature"] = min_temp
            await _save_store()
            await _update_active_sensor()
        finally:
            data["_saving"] = False
        return

    # -------------------------------------------------
    # SENSORS
    # -------------------------------------------------
    async def _update_selected_sensor():
        _sync_climates_view()
        mode = _edit_mode()
        schedule = _schedule_for_mode(mode, create=True) or {"active_climates": {}}
        mapping = schedule.get("active_climates", {}) or {}
        entities = [k for k, v in mapping.items() if v]
        hass.states.async_set(
            "sensor.toda_selected_climates",
            len(entities),
            {
                "entities": entities,
                "mode": mode,
                "runtime_mode": _runtime_mode(),
                "bewerkmodus": bool(ui.get("bewerkmodus")),
            },
        )
        _publish_bewerkmodus_sensor()
        
#    async def _update_blockdt_sensor():
#        entity_id = "sensor.toda_blockdt"
#        state = hass.states.get(entity_id)
#        if not state:
#            return
#
#        # force state refresh so attributes are re-read
#        hass.states.async_set(
#            entity_id,
#            state.state or "active",
#            state.attributes or {},
#        )
#
    # -------------------------------------------------
    # BLOCKDT SENSOR TRANSPORT
    # -------------------------------------------------
#    def _push_blockdt_sensor(payload: dict):
#        hass.states.async_set(
#            "sensor.toda_blockdt",
#            "active" if payload.get("active") else "inactive",
#            payload,
#        )

 #   blockdt_instance = blockdt.register_blockdt_services(
 #       hass,
 #       ui,
 #       _push_blockdt_sensor,
 #   )
#
#    hass.data[DOMAIN][entry.entry_id]["blockdt"] = blockdt_instance

#    async def _update_selected_climate_sensor():
#        climate = ui.get("selected_climate_weekvw")
#        if not climate:
#            hass.states.async_set("sensor.toda_selected_climate", "none", {})
#            return
#        schedule = _schedule()
#        cdata = schedule["climates"].get(climate)
#        if not cdata:
#            return
#        hass.states.async_set(
#            "sensor.toda_selected_climate",
#            climate,
#            {"climate": climate, "data": deepcopy(cdata)},
#        )
    async def _update_selected_climate_sensor():
        climate = ui.get("selected_climate_weekvw")
        if not climate:
            hass.states.async_set("sensor.toda_selected_climate", "none", {})
            return

        # Altijd vanuit store tonen; scheduledt-buffer mag pas bij Save naar Slimme Heating.
        cdata = _schedule()["climates"].get(climate)
        if not cdata:
            hass.states.async_set("sensor.toda_selected_climate", "none", {})
            return

        week_schedule = deepcopy(cdata.get("schedule", {}))

        hass.states.async_set(
            "sensor.toda_selected_climate",
            climate,
            {
                "climate": climate,
                "schedule": week_schedule,
            },
        )

    async def _update_selected_day_sensor():
        day = ui.get("selected_day")
        hass.states.async_set("sensor.toda_selected_day", day or "none", {})
 
    async def _publish_editor_sensors(hass: HomeAssistant, editor: dict):
        """
        Enige geldige editor publisher
        - 1 bron van waarheid
        - Volledige cleanup
        - Dynamische states
        - Geen ghost sensors
        """

        if not editor:
            return

        base = "sensor.toda_editor"

        # -------------------------------------------------
        # HARD RESET: verwijder ALLE oude editor sensors
        # -------------------------------------------------
        for state in list(hass.states.async_all()):
            eid = state.entity_id
            if eid.startswith("sensor.toda_editor"):
                hass.states.async_remove(eid)

        # -------------------------------------------------
        # META
        # -------------------------------------------------
        meta = editor.get("meta", {})
        hass.states.async_set(
            f"{base}_meta",
            meta.get("climate"),
            meta
        )

        # -------------------------------------------------
        # TEMPERATURE
        # -------------------------------------------------
        temp = editor.get("temperature", {})
        hass.states.async_set(
            f"{base}_temperature",
            temp.get("target"),
            {
                "current": temp.get("current"),
                "target": temp.get("target"),
                "min": temp.get("min", 5),
                "max": temp.get("max", 30),
                "step": temp.get("step", 0.5)
            }
        )

        # -------------------------------------------------
        # MODES (dynamisch, echte keys)
        # -------------------------------------------------
        modes = editor.get("modes", {})
        for mode_key, mode_data in modes.items():
            hass.states.async_set(
                f"{base}_mode_{mode_key}",
                mode_data.get("current"),
                {
                    "current": mode_data.get("current"),
                    "options": mode_data.get("options", [])
                }
            )

        # -------------------------------------------------
        # BLOCKS
        # -------------------------------------------------
        blocks = editor.get("blocks", [])
        hass.states.async_set(
            f"{base}_blocks",
            len(blocks),
            {
                "blocks": blocks
            }
        )

        # -------------------------------------------------
        # CENTRALE STATE SENSOR (alles in 1)
        # -------------------------------------------------
        hass.states.async_set(
            f"{base}_state",
            "active",
            editor
        )

#    async def _update_editor_sensor():
#        climate = ui.get("selected_climate_card")
#        day = ui.get("selected_day")
#        if not climate or not day:
#            hass.states.async_remove("sensor.toda_editor_climate")
#            return
#        schedule = _schedule()
#        cdata = schedule["climates"].get(climate)
#        if not cdata:
#            return
#        blocks = cdata.get("schedule", {}).get(day)
#        if blocks is None:
#            return
#        hass.states.async_set(
#            "sensor.toda_editor_climate",
#            climate,
#            {
#                "climate": climate,
#                "day": day,
#                "blocks": deepcopy(blocks),
#                "states": cdata.get("states"),
#                "config": cdata.get("config"),
#            },
#        )
#
    # -------------------------------------------------
    # INIT LOAD (per-mode pakketjes, testmode reset)
    # -------------------------------------------------
    stored = await _load_store()
    data["climate_schedules"] = stored.get("climate_schedules", {})
    data["active_climate_schedule"] = stored.get("active_climate_schedule", "default")
    if isinstance(stored.get("schedule_modes"), list):
        data["schedule_modes"] = stored["schedule_modes"]
    else:
        sm_state = hass.states.get(RUNTIME_MODE_SELECT)
        if sm_state:
            opts = [o for o in (sm_state.attributes.get("options") or []) if o not in ACTION_OPTIONS]
            if opts:
                data["schedule_modes"] = opts

    _ensure_active_schedule()
    _ensure_mode_packages_for_known_modes()
    root = _schedule_root()
    runtime = _runtime_mode() or root.get("active_runtime_mode") or (data.get("schedule_modes") or ["manual"])[0]
    root["active_runtime_mode"] = runtime
    if not _clean_mode_name(ui.get("edit_mode")):
        ui["edit_mode"] = runtime
    _sync_climates_view()
    _publish_bewerkmodus_sensor()
    _publish_heo_sensor()

    # -------------------------------------------------
    # INIT SNAPSHOTS (per mode package)
    # -------------------------------------------------
    for _mode, _pkg in (root.get("modes") or {}).items():
        for climate_entity in list((_pkg.get("climates") or {}).keys()):
            _ensure_climate_runtime(climate_entity, _mode)
            cdata = _pkg["climates"][climate_entity]
            prev = cdata.get("states")
            snap = _snapshot_climate_states(climate_entity, previous=prev)
            if snap:
                cdata["states"] = snap

    _mark_dirty()
    await _save_store()
    # -------------------------------------------------
    # REGISTER PYTHON SERVICES
    # -------------------------------------------------
    await async_register_services(hass)

    # -------------------------------------------------
    # SERVICES — CARD selector / weekvw
    # -------------------------------------------------
    async def service_commit_selectorvw(call: ServiceCall):
        # Trigger 1: sluiten knop lijst toevoegen/verwijderen
        await _flush_store(force=True)

    async def service_refresh_week_view(call: ServiceCall):
        """Ververs weekoverzicht-sensor (🏠 Slimme Heating – ...)."""
        await _update_selected_climate_sensor()

    async def service_set_view_mode(call: ServiceCall):
        """Schakel dashboard-weergave: week / schedule / both."""
        mode = (call.data.get("mode") or "").strip().lower()
        if mode not in ("week", "schedule", "both"):
            _LOGGER.warning("TODA set_view_mode: invalid mode=%s", mode)
            return
        hass.states.async_set("sensor.toda_view_mode", mode, {})

    async def service_scheduledt_save(call: ServiceCall):
        """Commit schedule-editor werkkopie naar store + refresh Slimme Heating."""
        if not scheduledt_instance.active or not scheduledt_instance.working:
            _LOGGER.warning("SCHEDULEDT SAVE: no active buffer")
            return
        for climate, wdata in scheduledt_instance.commit_payloads().items():
            cdata = _schedule()["climates"].get(climate)
            if not cdata:
                continue
            cdata["schedule"] = deepcopy(wdata.get("schedule", {}))
            if "states" in wdata:
                cdata["states"] = deepcopy(wdata.get("states"))
            if "config" in wdata:
                cdata["config"] = deepcopy(wdata.get("config"))
        _mark_dirty()
        await _flush_store(force=True)
        # nieuwe snapshot = opgeslagen staat
        scheduledt_instance.snapshot = deepcopy(scheduledt_instance.working)
        scheduledt_instance.dirty = False
        scheduledt_instance._push_live()
        await _update_selected_climate_sensor()
        # editor tonen vanuit opgeslagen/buffer-staat
        climate = scheduledt_instance.climate or ui.get("selected_climate_weekvw")
        day = ui.get("selected_day")
        if climate and day:
            await _publish_day_editor(climate, day)
        hass.states.async_set("sensor.toda_view_mode", "week", {})
        _LOGGER.warning("SCHEDULEDT SAVE committed climates=%s", list(scheduledt_instance.working.keys()))

    async def service_scheduledt_cancel(call: ServiceCall):
        """Annuleren: alleen kopie-dag/entiteit wijzigingen ongedaan (herstel laatste blok-snapshot)."""
        if not scheduledt_instance.active or not scheduledt_instance.climate:
            _LOGGER.warning("SCHEDULEDT CANCEL: no active buffer")
            return
        climate = scheduledt_instance.climate
        scheduledt_instance.cancel_copy()
        await _update_selected_climate_sensor()
        day = ui.get("selected_day")
        if day:
            await _publish_day_editor(climate, day)
        _LOGGER.warning("SCHEDULEDT CANCEL done climate=%s", climate)

    async def service_scheduledt_close(call: ServiceCall):
        """Sluiten: alles verwerpen (ook blok-editor) en terug naar store-staat."""
        climate = scheduledt_instance.climate or ui.get("selected_climate_weekvw")
        scheduledt_instance.close_discard()
        # herlaad editor/sensors vanuit store
        await _update_selected_climate_sensor()
        if climate:
            day = ui.get("selected_day")
            if day:
                # publish from store
                cdata = _schedule()["climates"].get(climate)
                if cdata and (cdata.get("schedule") or {}).get(day) is not None:
                    raw = {
                        "climate": climate,
                        "day": day,
                        "blocks": deepcopy(cdata["schedule"][day]),
                        "states": cdata.get("states"),
                        "config": cdata.get("config"),
                    }
                    hass.states.async_set("sensor.toda_editor_raw", climate, raw)
                    editor_model = _build_editor_model(raw, hass)
                    if editor_model:
                        await _publish_editor_sensors(hass, editor_model)
        ui["editor_open"] = False
        hass.states.async_set("sensor.toda_view_mode", "week", {})
        _LOGGER.warning("SCHEDULEDT CLOSE discarded climate=%s", climate)


    async def service_select_climate_weekvw(call: ServiceCall):
        climate = call.data.get("entity_id")
        if climate not in data["climates"]:
            return

        ui["selected_climate_weekvw"] = climate
        ui["selected_climate_editor"] = climate
        hass.states.async_set("sensor.toda_view_mode", "week", {})

        _sync_climates_view()
        _mark_dirty()

        # 🟢 Publiceer selector context
        await _publish_selector_context(climate)

        # Trigger 2: klik op entiteit → store write
        await _flush_store(force=True)

        # UI update voor weekvw
        await _update_selected_climate_sensor()

        # Event voor dashboard-navigatie (losse YAML/browser-kant luistert hierop)
        _cfg = {**(entry.data or {}), **(entry.options or {})}
        _dashboard, _view = beheer_view_from_config(_cfg)
        hass.bus.async_fire(
            "toda_thermostat_manager_entity_selected",
            {
                "entity_id": climate,
                "dashboard": _dashboard,
                "view": _view,
                "hidden_dashboard": (_cfg.get("hidden_dashboard") or "").strip() or _dashboard,
                "hidden_view": (_cfg.get("hidden_view") or "").strip() or "ToDa",
                "navigation_path": (_cfg.get("navigation_path") or "").strip(),
            },
        )

    async def service_select_day(call: ServiceCall):
        day = call.data.get("day")
        if not day:
            return

        climate = ui.get("selected_climate_weekvw")
        if not climate:
            return

        ui["selected_day"] = day
        ui["selected_climate_editor"] = climate
        ui["editor_open"] = True
        hass.states.async_set("sensor.toda_view_mode", "schedule", {})

        # Zorg dat scheduledt-buffer actief is voor deze climate (werkt op werkkopie)
        _ensure_scheduledt(climate)

        cdata = _working_climate_data(climate)
        if not cdata:
            return

        blocks = cdata.get("schedule", {}).get(day)
        if blocks is None:
            return

        raw = {
            "climate": climate,
            "day": day,
            "blocks": deepcopy(blocks),
            "states": cdata.get("states"),
            "config": cdata.get("config"),
        }

        hass.states.async_set(
            "sensor.toda_editor_raw",
            climate,
            raw,
        )

        editor_model = _build_editor_model(raw, hass)
        await _publish_editor_sensors(hass, editor_model)
        
    # -------------------------------------------------
    # AUTOSAVE
    # -------------------------------------------------
    async def _autosave(now):
        if not ui.get("editor_open"):
            await _flush_store(force=False)

    async_track_time_interval(hass, _autosave, AUTOSAVE_INTERVAL)


    # -------------------------------------------------
    # BLOCKDT BUFFER WRITE SERVICE
    # -------------------------------------------------
#   async def service_blockdt_write_buffer(call: ServiceCall):
#       """
#       Wordt aangeroepen door de editor card.
#       Leest sensor.toda_blockdt_buffer en schrijft
#       het block terug naar de schedule structuur.
#       """
#
#       state = hass.states.get("sensor.toda_blockdt_buffer")
#
#       if not state:
#           _LOGGER.error("BLOCKDT BUFFER SENSOR NOT FOUND")
#           return
#
#       payload = state.attributes or {}
#
#       climate = payload.get("climate")
#       index = payload.get("index")
#       block = payload.get("block")
#
#       if climate is None or index is None or block is None:
#           _LOGGER.error("BLOCKDT BUFFER INVALID PAYLOAD")
#           return
#
#       day = ui.get("selected_day")
#       if not day:
#           _LOGGER.error("BLOCKDT NO SELECTED DAY")
#           return
#
#       schedule = _schedule()
#
#       try:
#           blocks = schedule["climates"][climate]["schedule"][day]
#           blocks[index] = block
#           _LOGGER.error("BLOCKDT WRITE SUCCESS %s", block)
#
#       except Exception as e:
#           _LOGGER.error("BLOCKDT WRITE FAILED: %s", e)
#           return
#
#       _mark_dirty()
#       await _flush_store(force=True)
#
#       raw = {
#           "climate": climate,
#           "day": day,
#           "blocks": deepcopy(blocks),
#           "states": schedule["climates"][climate].get("states"),
#           "config": schedule["climates"][climate].get("config"),
#       }
#
#       editor_model = _build_editor_model(raw, hass)
#       await _publish_editor_sensors(hass, editor_model)
#
#       await _update_active_sensor(climate)


    # -------------------------------------------------
    # REGISTER SERVICES
    # -------------------------------------------------

    # Card selectorvw / Card weekvw
    hass.services.async_register(DOMAIN, "commit_selectorvw", service_commit_selectorvw)
    hass.services.async_register(DOMAIN, "select_climate_weekvw", service_select_climate_weekvw)
    hass.services.async_register(DOMAIN, "select_day", service_select_day)
    hass.services.async_register(DOMAIN, "refresh_week_view", service_refresh_week_view)
    hass.services.async_register(DOMAIN, "set_view_mode", service_set_view_mode)
    hass.services.async_register(DOMAIN, "scheduledt_save", service_scheduledt_save)
    hass.services.async_register(DOMAIN, "scheduledt_cancel", service_scheduledt_cancel)
    hass.services.async_register(DOMAIN, "scheduledt_close", service_scheduledt_close)

#    # Block editor
#    hass.services.async_register(
#        DOMAIN,
#        "blockdt_write_buffer",
#        service_blockdt_write_buffer,
#    )


    # -------------------------------------------------
    # COPY DAYS DIALOG (sensor init)
    # -------------------------------------------------
    hass.states.async_set(
        "sensor.toda_copy_dialog",
        "closed",
        {"open": False, "source_day": None, "source_climate": None, "target_days": []},
    )

    # -------------------------------------------------
    # SCHEDULEDT (schedule editor RAM buffer)
    # -------------------------------------------------
    scheduledt_instance = scheduledt.ScheduleDT(hass)
    data["scheduledt"] = scheduledt_instance
    hass.data[DOMAIN]["scheduledt"] = scheduledt_instance
    scheduledt_instance._push_live()

    def _working_climate_data(climate: str):
        """Return schedule climate data from scheduledt buffer when active, else store."""
        if scheduledt_instance.active:
            w = scheduledt_instance.get_climate_data(climate)
            if w is not None:
                return w
        return _schedule()["climates"].get(climate)

    def _ensure_scheduledt(climate: str):
        cdata = _schedule()["climates"].get(climate)
        if not cdata:
            return None
        scheduledt_instance.ensure(climate, cdata)
        return scheduledt_instance

    async def _publish_day_editor(climate: str, day: str):
        cdata = _working_climate_data(climate)
        if not cdata:
            return
        blocks = (cdata.get("schedule") or {}).get(day)
        if blocks is None:
            return
        raw = {
            "climate": climate,
            "day": day,
            "blocks": deepcopy(blocks),
            "states": cdata.get("states"),
            "config": cdata.get("config"),
        }
        hass.states.async_set("sensor.toda_editor_raw", climate, raw)
        editor_model = _build_editor_model(raw, hass)
        if editor_model:
            await _publish_editor_sensors(hass, editor_model)


    # -------------------------------------------------
    # EDITOR WIRING
    # -------------------------------------------------
    editor.register_editor_services(
        hass,
        data,
        ui,
        _schedule,               # get_schedule
        _mark_dirty,
        _flush_store,
        _update_selected_sensor, # push_selected_sensor
#        blockdt_instance,
    )

    climates_days.register_services(
        hass,
        data,
        ui,
        _schedule,
        _mark_dirty,
        _flush_store,
        _build_editor_model,
        _publish_editor_sensors,
        _update_selected_climate_sensor,
    )

    # -------------------------------------------------
    # COPY ENTITIES DIALOG (sensor init + services)
    # -------------------------------------------------
    hass.states.async_set(
        "sensor.toda_copy_entities_dialog",
        "closed",
        {"open": False, "source_day": None, "source_climate": None, "target_days": [], "target_entities": []},
    )
    climates_entities.register_services(
        hass,
        data,
        ui,
        _schedule,
        _mark_dirty,
        _flush_store,
        _build_editor_model,
        _publish_editor_sensors,
        _update_selected_climate_sensor,
    )

    # -------------------------------------------------
    # BLOCKDT TRANSPORT (DT → SENSOR)
    # -------------------------------------------------
#    def _push_blockdt_sensor(payload: dict):
#        hass.states.async_set(
#            "sensor.toda_blockdt",
#            "active" if payload.get("active") else "inactive",
#            payload,
#        )
    def _push_blockdt_sensor(payload: dict):
        """Transportlaag: publiceert BlockDT state naar HA sensor"""
        hass.states.async_set(
            "sensor.toda_blockdt_buffer",
            "active" if payload.get("active") else "inactive",
            attributes=payload,
        )
#    # -------------------------------------------------
#    # BLOCKDT BUFFER LISTENER (SENSOR → EDITOR APPLY)
#    # -------------------------------------------------
#    async def _on_blockdt_buffer(event):
#        new_state = event.data.get("new_state")
#        if not new_state:
#            return
#
#        if new_state.state != "ready":
#            return
#
#        payload = new_state.attributes
#        if not payload:
#            _LOGGER.error("BLOCKDT BUFFER EMPTY")
#            return
#
#        _LOGGER.error("BLOCKDT BUFFER RECEIVED")
#
#        climate = payload.get("climate")
#        index = payload.get("index")
#        block = payload.get("block")
#        states = payload.get("states")
#
#        if climate is None or index is None or block is None:
#            _LOGGER.error("BLOCKDT BUFFER INVALID PAYLOAD")
#            return
#
#        day = ui.get("selected_day")
#        if not day:
#            _LOGGER.error("BLOCKDT NO SELECTED DAY")
#            return
#
#        schedule = _schedule()
#
#        try:
#            blocks = schedule["climates"][climate]["schedule"][day]
#            blocks[index] = block
#            _LOGGER.error("BLOCKDT NIEUW BLOCK = %s", block)
#        except Exception as e:
#            _LOGGER.error("BLOCKDT APPLY FAILED: %s", e)
#            return
#
#        _mark_dirty()
#        await _flush_store(force=True)
#
#        # rebuild editor
#        raw = {
#            "climate": climate,
#            "day": day,
#            "blocks": deepcopy(blocks),
#            "states": schedule["climates"][climate].get("states"),
#            "config": schedule["climates"][climate].get("config"),
#        }
#
#        editor_model = _build_editor_model(raw, hass)
#        await _publish_editor_sensors(hass, editor_model)
#        
#        await _update_active_sensor(climate)
#
#        _LOGGER.error("BLOCKDT APPLY SUCCESS")
    # -------------------------------------------------
    # BLOCKDT WIRING
    # -------------------------------------------------
#    blockdt_instance = blockdt.register_blockdt_services(
#        hass,
#        data,
#        ui,
#        _push_blockdt_sensor,
#    )
    # -------------------------------------------------
    # BLOCKDT WIRING
    # -------------------------------------------------
 #   blockdt_instance = blockdt.register_blockdt_services(
 #       hass,
 #       data,
 #       ui,
 #   )
    # -------------------------------------------------
    # BLOCKDT WIRING
    # -------------------------------------------------
    _LOGGER.error("BLOCKDT WIRING REACHED")
    
    _LOGGER.error("BLOCKDT WIRING REACHED")
    
    blockdt_instance = blockdt.register_blockdt_services(
        hass,
        data,
    )
#    async_track_state_change_event(
#        hass,
#        "sensor.toda_blockdt_buffer",
#        _on_blockdt_buffer
#    )
    
    # store DT editor instance
    hass.data[DOMAIN][entry.entry_id]["blockdt"] = blockdt_instance
    hass.data[DOMAIN]["blockdt"] = blockdt_instance
    
    # expose write service for services.py
#   hass.data[DOMAIN]["blockdt_write_buffer"] = service_blockdt_write_buffer
    
    # 🔹 Forceer schone BlockDT buffer bij startup
    hass.states.async_set(
        "sensor.toda_blockdt_buffer",
        "inactive",
        {"active": False}
    )

    # 🔹 Forceer schone BlockDT live-sensor bij startup (dashboard-visibility)
    hass.states.async_set(
        "sensor.toda_blockdt_live",
        "inactive",
        {"active": False, "index": None, "block": None, "climate": None, "states": {}, "modes": {}, "meta": {}, "config": {}, "dirty": False, "source": "blockdt_live"}
    )

    # 🔹 Neutraliseer oude legacy sensor indien nog aanwezig
    if hass.states.get("sensor.toda_blockdt"):
        hass.states.async_set(
            "sensor.toda_blockdt",
            "inactive",
            {}
        )

    # -------------------------------------------------
    # BLOCKDT SENSOR PUBLISHER
    # -------------------------------------------------
 #   def _update_blockdt_sensor(payload: dict):
 #       """
 #       Publiceert de Design-Time block editor state
 #       naar 1 centrale sensor voor de UI.
 #       """
 #       hass.states.async_set(
 #           "sensor.toda_blockdt",
 #           "active" if payload.get("active") else "inactive",
 #           payload,
 #       )
    # expose helpers for services.py
    hass.data[DOMAIN]["schedule"] = _schedule
    hass.data[DOMAIN]["schedule_for_mode"] = _schedule_for_mode
    hass.data[DOMAIN]["runtime_mode"] = _runtime_mode
    hass.data[DOMAIN]["edit_mode"] = _edit_mode
    hass.data[DOMAIN]["ui"] = ui
    hass.data[DOMAIN]["mark_dirty"] = _mark_dirty
    hass.data[DOMAIN]["flush_store"] = _flush_store
    hass.data[DOMAIN]["build_editor_model"] = _build_editor_model
    hass.data[DOMAIN]["publish_editor_sensors"] = _publish_editor_sensors
    hass.data[DOMAIN]["update_active_sensor"] = _update_active_sensor
    hass.data[DOMAIN]["update_selected_climate_sensor"] = _update_selected_climate_sensor

    selector.register_selector_services(
        hass,
        data,
        ui,
        _schedule,
        lambda: None,
        _update_selected_sensor,
    )

    select_deselect_all_entities.register_select_deselect_all_services(hass)

    RENAME_ENTITY = "input_select.toda_schedule_modes_rename"

    def _renameable_modes(options):
        blocked = PROTECTED_MODES | set(ACTION_OPTIONS)
        return [o for o in options if o not in blocked]

    async def _sync_rename_helper(options, preferred=None):
        rename_opts = _renameable_modes(options)
        ren_state = hass.states.get(RENAME_ENTITY)
        if not ren_state:
            return
        cur = ren_state.state
        if list(ren_state.attributes.get("options") or []) != rename_opts:
            await hass.services.async_call(
                "input_select",
                "set_options",
                {"entity_id": RENAME_ENTITY, "options": rename_opts},
                blocking=True,
            )
        target = preferred if preferred in rename_opts else (cur if cur in rename_opts else (rename_opts[0] if rename_opts else None))
        if target and cur != target:
            await hass.services.async_call(
                "input_select",
                "select_option",
                {"entity_id": RENAME_ENTITY, "option": target},
                blocking=True,
            )

    async def service_add_schedule_mode(call):
        entity_id = "input_select.toda_schedule_modes"
        state = hass.states.get(entity_id)
        if not state:
            return
        options = list(state.attributes.get("options") or [])
        name = (call.data.get("name") or "").strip()
        if not name:
            return
        if name in options or name in PROTECTED_MODES or name in ACTION_OPTIONS or name in MODE_NOISE:
            return
        # active runtime modes only; edit actions live in ACTION_SELECT
        options = [o for o in options if o not in ACTION_OPTIONS] + [name]
        await hass.services.async_call(
            "input_select",
            "set_options",
            {"entity_id": entity_id, "options": options},
            blocking=True,
        )
        data["schedule_modes"] = [o for o in options if o not in ACTION_OPTIONS]
        for _sch in data.get("climate_schedules", {}).values():
            if not isinstance(_sch, dict):
                continue
            _modes = _sch.setdefault("modes", {})
            if name not in _modes:
                _modes[name] = {"active_climates": {}, "climates": {}}
            _sch.setdefault("active_climates_by_mode", {}).setdefault(
                name, _modes[name]["active_climates"]
            )
        await _save_store()
        await _sync_rename_helper(options, preferred=name)

    async def service_remove_schedule_mode(call):
        entity_id = "input_select.toda_schedule_modes"
        state = hass.states.get(entity_id)
        if not state:
            return
        options = list(state.attributes.get("options") or [])
        name = (call.data.get("name") or state.state or "").strip()
        if not name or name in PROTECTED_MODES or name in ACTION_OPTIONS:
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": "ToDa", "message": f"Cannot remove '{name}'."},
                blocking=False,
            )
            return
        if name not in options:
            return
        options = [o for o in options if o != name]
        await hass.services.async_call(
            "input_select",
            "set_options",
            {"entity_id": entity_id, "options": options},
            blocking=True,
        )
        if state.state == name:
            fallback = next((o for o in options if o not in ACTION_OPTIONS), None)
            if fallback:
                await hass.services.async_call(
                    "input_select",
                    "select_option",
                    {"entity_id": entity_id, "option": fallback},
                    blocking=True,
                )
        data["schedule_modes"] = [o for o in options if o not in ACTION_OPTIONS]
        for _sch in data.get("climate_schedules", {}).values():
            if not isinstance(_sch, dict):
                continue
            # pakketje blijft bewaard (opnieuw toevoegen hergebruikt het)
            if _sch.get("active_runtime_mode") == name:
                _sch["active_runtime_mode"] = (
                    next((o for o in options if o not in ACTION_OPTIONS), "manual")
                )
        if ui.get("edit_mode") == name:
            ui["edit_mode"] = _runtime_mode()
        await _save_store()
        await _sync_rename_helper(options)

    async def service_rename_schedule_mode(call):
        entity_id = "input_select.toda_schedule_modes"
        state = hass.states.get(entity_id)
        if not state:
            return
        options = list(state.attributes.get("options") or [])
        old_name = (call.data.get("old_name") or "").strip()
        new_name = (call.data.get("new_name") or "").strip()
        blocked = PROTECTED_MODES | set(ACTION_OPTIONS) | MODE_NOISE
        if not old_name or not new_name:
            return
        if old_name in blocked or new_name in blocked:
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": "ToDa", "message": f"Cannot rename '{old_name}'."},
                blocking=False,
            )
            return
        if old_name not in options:
            return
        if new_name in options and new_name != old_name:
            return
        options = [new_name if o == old_name else o for o in options]
        await hass.services.async_call(
            "input_select",
            "set_options",
            {"entity_id": entity_id, "options": options},
            blocking=True,
        )
        if state.state == old_name:
            await hass.services.async_call(
                "input_select",
                "select_option",
                {"entity_id": entity_id, "option": new_name},
                blocking=True,
            )
        data["schedule_modes"] = [o for o in options if o not in ACTION_OPTIONS]
        for _sch in data.get("climate_schedules", {}).values():
            if not isinstance(_sch, dict):
                continue
            _modes = _sch.setdefault("modes", {})
            if old_name in _modes and new_name not in _modes:
                _modes[new_name] = _modes.pop(old_name)
            elif old_name in _modes:
                _modes.pop(old_name, None)
            _modes.setdefault(new_name, {"active_climates": {}, "climates": {}})
            _by = _sch.setdefault("active_climates_by_mode", {})
            if old_name in _by and new_name not in _by:
                _by[new_name] = _by.pop(old_name)
            elif old_name in _by:
                _by.pop(old_name, None)
            _by[new_name] = _modes[new_name]["active_climates"]
            if _sch.get("active_runtime_mode") == old_name:
                _sch["active_runtime_mode"] = new_name
        if ui.get("edit_mode") == old_name:
            ui["edit_mode"] = new_name
        await _save_store()
        await _sync_rename_helper(options, preferred=new_name)

    async def service_duplicate_schedule_mode(call):
        entity_id = "input_select.toda_schedule_modes"
        state = hass.states.get(entity_id)
        if not state:
            return
        options = list(state.attributes.get("options") or [])
        source = (call.data.get("source_name") or call.data.get("name") or "").strip()
        new_name = (call.data.get("new_name") or "").strip()
        blocked = PROTECTED_MODES | set(ACTION_OPTIONS) | MODE_NOISE

        async def _duplicate_error(message):
            await hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": "ToDa", "message": message},
                blocking=False,
            )

        if not new_name:
            await _duplicate_error("Enter a new name to duplicate.")
            return
        if not source or source in blocked or source not in options:
            await _duplicate_error("Choose an existing schedule mode to duplicate.")
            return
        if new_name in blocked:
            await _duplicate_error(f"'{new_name}' is not a valid new name.")
            return
        if new_name in options:
            await _duplicate_error(
                f"Schedule mode '{new_name}' already exists; choose another name "
                "(existing modes are not overwritten)."
            )
            return
        # active runtime modes only; edit actions live in ACTION_SELECT
        options = [o for o in options if o not in ACTION_OPTIONS] + [new_name]
        await hass.services.async_call(
            "input_select",
            "set_options",
            {"entity_id": entity_id, "options": options},
            blocking=True,
        )
        data["schedule_modes"] = [o for o in options if o not in ACTION_OPTIONS]
        for _sch in data.get("climate_schedules", {}).values():
            if not isinstance(_sch, dict):
                continue
            _modes = _sch.setdefault("modes", {})
            src_pkg = _modes.get(source)
            if not isinstance(src_pkg, dict):
                src_pkg = {"active_climates": {}, "climates": {}}
            _modes[new_name] = deepcopy(src_pkg)
            _by = _sch.setdefault("active_climates_by_mode", {})
            _by[new_name] = _modes[new_name].setdefault("active_climates", {})
        await _save_store()
        await _sync_rename_helper(options, preferred=new_name)

    def _discard_open_editors():
        sdt = data.get("scheduledt")
        if sdt is not None and getattr(sdt, "active", False):
            sdt.close_discard()
        bdt = data.get("blockdt")
        if bdt is not None and getattr(bdt, "active", False):
            bdt.cancel()

    async def service_set_bewerkmodus(call):
        enabled = bool(call.data.get("enabled"))
        _discard_open_editors()
        ui["bewerkmodus"] = enabled
        if enabled:
            if not _clean_mode_name(ui.get("edit_mode")):
                ui["edit_mode"] = _runtime_mode()
        else:
            # terug naar runtime-mode; runtime zelf wordt niet overschreven
            ui["edit_mode"] = _runtime_mode()
        _publish_bewerkmodus_sensor()
        await _update_selected_sensor()
        await _update_selected_climate_sensor()

    async def service_set_heo_koppeling(call):
        enabled = bool(call.data.get("enabled"))
        ui["heo_koppeling"] = enabled
        _publish_heo_sensor()
        await _update_selected_sensor()
        _mark_dirty()
        await _save_store()
        _LOGGER.info("ToDa HEO link %s", "on" if enabled else "off")

    async def service_set_heo_gate(call):
        if "enabled" in call.data:
            ui["heo_gate"] = bool(call.data.get("enabled"))
        entity_id = call.data.get("entity_id")
        if isinstance(entity_id, str) and entity_id.strip():
            ui["heo_gate_entity"] = entity_id.strip()
        _publish_heo_sensor()
        await _update_selected_sensor()
        _mark_dirty()
        await _save_store()
        # bij wijziging direct scheduler-run zodat gate-wissel niet 15 min wacht
        run_now = hass.data.get(DOMAIN, {}).get("run_scheduler_now")
        if run_now:
            await run_now()
        _LOGGER.info("ToDa HEO gate %s (entity=%s)", "on" if ui.get("heo_gate") else "off", ui.get("heo_gate_entity"))

    async def service_set_edit_mode(call):
        mode = _clean_mode_name(call.data.get("mode"))
        if not mode:
            return
        _discard_open_editors()
        _ensure_mode_package(mode, create=True)
        ui["edit_mode"] = mode
        await _update_selected_sensor()
        await _update_selected_climate_sensor()

    hass.services.async_register(DOMAIN, "add_schedule_mode", service_add_schedule_mode)
    hass.services.async_register(DOMAIN, "remove_schedule_mode", service_remove_schedule_mode)
    hass.services.async_register(DOMAIN, "rename_schedule_mode", service_rename_schedule_mode)
    hass.services.async_register(DOMAIN, "duplicate_schedule_mode", service_duplicate_schedule_mode)
    hass.services.async_register(DOMAIN, "set_bewerkmodus", service_set_bewerkmodus)
    hass.services.async_register(DOMAIN, "set_edit_mode", service_set_edit_mode)
    hass.services.async_register(DOMAIN, "set_heo_koppeling", service_set_heo_koppeling)
    hass.services.async_register(DOMAIN, "set_heo_gate", service_set_heo_gate)

    # -------------------------------------------------
    # SCHEDULE MODE UI LOGIC (moved from automations to .py)
    # -------------------------------------------------
    MAIN_SELECT = "input_select.toda_schedule_modes"
    ACTION_SELECT = "input_select.toda_schedule_modes_actie_2"
    RENAME_SELECT = "input_select.toda_schedule_modes_rename"
    NAME_TEXT = "input_text.toda_schedule_mode_naam_2"

    async def _ensure_schedule_mode_options(_now=None):
        # actie_2
        astate = hass.states.get(ACTION_SELECT)
        if astate:
            want_a = ["Choose", "➕ Add", "➖ Remove", "✏️ Rename", "📋 Duplicate"]
            if list(astate.attributes.get("options") or []) != want_a:
                await hass.services.async_call("input_select", "set_options", {"entity_id": ACTION_SELECT, "options": want_a}, blocking=True)

        # main select: active runtime modes only; actions live in ACTION_SELECT
        stored_modes = data.get("schedule_modes") or ["manual", "off", "schedule", "vacation", "away"]
        # ensure fixed modes exist and order-stable; keep custom modes; strip actions
        base = [m for m in stored_modes if m not in ACTION_OPTIONS]
        for fixed in ["manual", "off", "vacation"]:
            if fixed not in base:
                base.insert(["manual", "off", "vacation"].index(fixed), fixed)
        want_m = base
        prev_modes = data.get("schedule_modes")
        data["schedule_modes"] = base
        # ensure per-mode pakketjes exist (empty start, no copy)
        changed = prev_modes != base
        for _sch in data.get("climate_schedules", {}).values():
            if not isinstance(_sch, dict):
                continue
            _modes = _sch.setdefault("modes", {})
            _by = _sch.setdefault("active_climates_by_mode", {})
            for _mode in base:
                if _mode not in _modes:
                    _modes[_mode] = {"active_climates": {}, "climates": {}}
                    changed = True
                if _mode not in _by:
                    _by[_mode] = _modes[_mode]["active_climates"]
                    changed = True
        if changed:
            await _save_store()
        mstate = hass.states.get(MAIN_SELECT)
        if mstate:
            opts = list(mstate.attributes.get("options") or [])
            if opts != want_m:
                cur = mstate.state
                await hass.services.async_call("input_select", "set_options", {"entity_id": MAIN_SELECT, "options": want_m}, blocking=True)
                if cur not in want_m:
                    fallback = next((o for o in want_m if o not in ACTION_OPTIONS), "schedule")
                    await hass.services.async_call("input_select", "select_option", {"entity_id": MAIN_SELECT, "option": fallback}, blocking=True)

        # rename select: only renameable modes
        rstate = hass.states.get(RENAME_SELECT)
        if rstate:
            blocked = set(PROTECTED_MODES) | set(ACTION_OPTIONS)
            want_r = [o for o in base if o not in blocked]
            cur_r_opts = list(rstate.attributes.get("options") or [])
            cur_r = rstate.state
            if cur_r_opts != want_r:
                await hass.services.async_call("input_select", "set_options", {"entity_id": RENAME_SELECT, "options": want_r}, blocking=True)
            target = cur_r if cur_r in want_r else (want_r[0] if want_r else None)
            if target and cur_r != target:
                await hass.services.async_call("input_select", "select_option", {"entity_id": RENAME_SELECT, "option": target}, blocking=True)

    async def _schedule_modes_startup(_event=None):
        await _ensure_schedule_mode_options()

    async def _handle_main_select_change(event):
        new_state = event.data.get("new_state")
        if not new_state:
            return
        val = new_state.state
        # runtime mode is automation-controlled: always persist the new selection
        runtime = _clean_mode_name(val)
        if runtime:
            root = _schedule_root()
            root["active_runtime_mode"] = runtime
            _ensure_mode_package(runtime, create=True)
            _mark_dirty()
            if not ui.get("bewerkmodus"):
                ui["edit_mode"] = runtime

        # keep actions bottom / restore missing
        await _ensure_schedule_mode_options()
        await _update_selected_sensor()
        await _save_store()
        run_now = hass.data.get(DOMAIN, {}).get("run_scheduler_now")
        if run_now:
            await run_now(True)

    async def _handle_add_button(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state or new_state.state == old_state.state:
            return
        name_state = hass.states.get(NAME_TEXT)
        name = name_state.state if name_state else ""
        await hass.services.async_call(DOMAIN, "add_schedule_mode", {"name": name}, blocking=True)
        await hass.services.async_call("input_select", "select_option", {"entity_id": ACTION_SELECT, "option": "Choose"}, blocking=True)
        await _ensure_schedule_mode_options()

    async def _handle_remove_button(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state or new_state.state == old_state.state:
            return
        sel = hass.states.get(RENAME_SELECT)
        name = sel.state if sel else ""
        await hass.services.async_call(DOMAIN, "remove_schedule_mode", {"name": name}, blocking=True)
        await hass.services.async_call("input_select", "select_option", {"entity_id": ACTION_SELECT, "option": "Choose"}, blocking=True)
        await _ensure_schedule_mode_options()

    async def _handle_rename_button(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state or new_state.state == old_state.state:
            return
        old_sel = hass.states.get(RENAME_SELECT)
        new_name_state = hass.states.get(NAME_TEXT)
        old_name = old_sel.state if old_sel else ""
        new_name = new_name_state.state if new_name_state else ""
        await hass.services.async_call(DOMAIN, "rename_schedule_mode", {"old_name": old_name, "new_name": new_name}, blocking=True)
        await hass.services.async_call("input_select", "select_option", {"entity_id": ACTION_SELECT, "option": "Choose"}, blocking=True)
        await _ensure_schedule_mode_options()

    async def _handle_duplicate_button(event):
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if not new_state or not old_state or new_state.state == old_state.state:
            return
        src_sel = hass.states.get(RENAME_SELECT)
        new_name_state = hass.states.get(NAME_TEXT)
        source = src_sel.state if src_sel else ""
        new_name = new_name_state.state if new_name_state else ""
        await hass.services.async_call(
            DOMAIN, "duplicate_schedule_mode",
            {"source_name": source, "new_name": new_name},
            blocking=True,
        )
        await hass.services.async_call("input_select", "select_option", {"entity_id": ACTION_SELECT, "option": "Choose"}, blocking=True)
        await _ensure_schedule_mode_options()

    entry.async_on_unload(hass.bus.async_listen("homeassistant_started", _schedule_modes_startup))
    entry.async_on_unload(async_track_state_change_event(hass, [MAIN_SELECT], _handle_main_select_change))
    entry.async_on_unload(async_track_state_change_event(hass, ["input_button.toda_add_schedule_mode"], _handle_add_button))
    entry.async_on_unload(async_track_state_change_event(hass, ["input_button.toda_remove_schedule_mode"], _handle_remove_button))
    entry.async_on_unload(async_track_state_change_event(hass, ["input_button.toda_rename_schedule_mode"], _handle_rename_button))
    entry.async_on_unload(async_track_state_change_event(hass, ["input_button.toda_duplicate_schedule_mode"], _handle_duplicate_button))
    async def _handle_gate_entity_change(event):
        if not ui.get("heo_gate"):
            return
        run_now = hass.data.get(DOMAIN, {}).get("run_scheduler_now")
        if run_now:
            await run_now(True)

    # luister op de geconfigureerde gate-entiteit (her-run bij wijziging)
    entry.async_on_unload(async_track_state_change_event(hass, [ui.get("heo_gate_entity") or HEO_GATE_DEFAULT_ENTITY], _handle_gate_entity_change))

    hass.async_create_task(_ensure_schedule_mode_options())

    # -------------------------------------------------
    # PLATFORMS
    # -------------------------------------------------
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await _update_selected_sensor()
    await async_start_scheduler(hass)
    _LOGGER.error("TODA async_setup_entry FINISHED")
    return True

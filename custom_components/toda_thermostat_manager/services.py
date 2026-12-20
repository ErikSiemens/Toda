from __future__ import annotations

import logging
from copy import deepcopy

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


# ---------------------------
# UPDATE EDITOR FIELD
# ---------------------------
def _t2m(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _m2t(m: int) -> str:
    m = max(0, min(1440, int(m)))
    h = m // 60
    mm = m % 60
    return f"{h:02d}:{mm:02d}"


def _clamp_block_times(block: dict, changed: str) -> None:
    # Houd start < end (kwartierlogica). Optie 2: schuif de andere kant mee.
    start = _t2m(block["start"])
    end = _t2m(block["end"])

    if changed in ("start_hour", "start_minute"):
        if start >= end:
            end = start + 15
            if end > 1440:
                end = 1440
                start = end - 15
        block["start"] = _m2t(start)
        block["end"] = _m2t(end)
        return

    if changed in ("end_hour", "end_minute"):
        if end <= start:
            start = end - 15
            if start < 0:
                start = 0
                end = start + 15
        block["start"] = _m2t(start)
        block["end"] = _m2t(end)
        return

    # safety net
    if start >= end:
        if end >= 1440:
            end = 1440
            start = 1425
        else:
            start = max(0, end - 15)
        block["start"] = _m2t(start)
        block["end"] = _m2t(end)


async def async_blockdt_update_field(call: ServiceCall):

    hass = call.hass

    field = call.data.get("field")
    value = call.data.get("value")

    blockdt = hass.data.get(DOMAIN, {}).get("blockdt")

    if not blockdt or not blockdt.block:
        _LOGGER.warning("BLOCKDT RAM NOT AVAILABLE")
        return

    block = blockdt.block

    _LOGGER.warning("BLOCKDT UPDATE FIELD %s = %s", field, value)

    try:

        if field == "temperature":
            block["temperature"] = float(value)

        elif field == "start_hour":
            h, m = block["start"].split(":")
            block["start"] = f"{int(value):02d}:{m}"
            _clamp_block_times(block, field)

        elif field == "start_minute":
            h, m = block["start"].split(":")
            block["start"] = f"{h}:{int(value):02d}"
            _clamp_block_times(block, field)

        elif field == "end_hour":
            h, m = block["end"].split(":")
            block["end"] = f"{int(value):02d}:{m}"
            _clamp_block_times(block, field)

        elif field == "end_minute":
            h, m = block["end"].split(":")
            block["end"] = f"{h}:{int(value):02d}"
            _clamp_block_times(block, field)

        else:
            blockdt.states[field] = value

        blockdt.dirty = True

        # update live sensor (ook na clamp: UI toont gecorrigeerde waarde)
        blockdt._push_live()

    except Exception as e:
        _LOGGER.warning("BLOCKDT UPDATE FAILED %s", e)


# ---------------------------
# WRITE BUFFER
# ---------------------------
async def async_blockdt_write_buffer(call: ServiceCall):

    hass: HomeAssistant = call.hass

    _LOGGER.warning("BLOCKDT SERVICE CALLED")

    buffer = hass.states.get("sensor.toda_blockdt_buffer")

    if buffer is None:
        _LOGGER.warning("BLOCKDT BUFFER SENSOR NOT FOUND")
        return

    payload = buffer.attributes or {}

    climate = payload.get("climate")
    index = payload.get("index")

    # 🔧 FIX: block kopiëren en states toevoegen
    block = dict(payload.get("block") or {})
    states = payload.get("states") or {}
    block["states"] = states

    _LOGGER.warning("BLOCKDT PAYLOAD %s", payload)

    if climate is None or index is None or not block:
        _LOGGER.warning("BLOCKDT INVALID PAYLOAD")
        return

    data = hass.data.get(DOMAIN, {})

    if not data:
        _LOGGER.warning("BLOCKDT DOMAIN DATA NOT FOUND")
        return

    schedule_fn = data.get("schedule")
    ui = data.get("ui")

    if not schedule_fn or not ui:
        _LOGGER.warning("BLOCKDT SCHEDULE/UI NOT FOUND")
        return

    schedule = schedule_fn()

    day = ui.get("selected_day")

    if not day:
        _LOGGER.warning("BLOCKDT NO SELECTED DAY")
        return

    try:
        from .editor import merge_block_into_day

        scheduledt = data.get("scheduledt")
        cdata = schedule["climates"].get(climate)
        if not cdata:
            _LOGGER.warning("BLOCKDT WRITE: unknown climate %s", climate)
            return

        # Werk in scheduledt-buffer (geen store-write). Snapshot na block-merge.
        if scheduledt is not None:
            scheduledt.ensure(climate, cdata)
            working = scheduledt.get_climate_data(climate) or cdata
        else:
            working = cdata

        blocks = deepcopy((working.get("schedule") or {}).get(day) or [])
        merged = merge_block_into_day(blocks, index, block)
        if merged is None:
            _LOGGER.warning(
                "BLOCKDT MERGE REJECTED climate=%s day=%s index=%s block=%s",
                climate, day, index, block,
            )
            return

        if scheduledt is not None:
            scheduledt.ensure_climate(climate, cdata)
            scheduledt.set_day_blocks(climate, day, merged, snapshot=True)
            blocks = merged
        else:
            # fallback (zou niet mogen voorkomen)
            schedule["climates"][climate]["schedule"][day] = merged
            blocks = merged
            if "mark_dirty" in data:
                data["mark_dirty"]()
            if "flush_store" in data:
                await data["flush_store"](force=True)

        _LOGGER.warning("BLOCKDT WRITE SUCCESS merged=%s (scheduledt=%s)", len(blocks), scheduledt is not None)

    except Exception as e:
        _LOGGER.warning("BLOCKDT WRITE FAILED %s", e)
        return

    # Ververs editor + weekoverzicht vanuit werkkopie (geen store-commit)
    source = (scheduledt.get_climate_data(climate) if scheduledt and scheduledt.active else None) or schedule["climates"].get(climate) or {}
    raw = {
        "climate": climate,
        "day": day,
        "blocks": deepcopy((source.get("schedule") or {}).get(day) or []),
        "states": source.get("states"),
        "config": source.get("config"),
    }

    if "build_editor_model" in data:
        editor_model = data["build_editor_model"](raw, hass)
        if editor_model and "publish_editor_sensors" in data:
            await data["publish_editor_sensors"](hass, editor_model)

# refresh Slimme Heating alleen bij scheduledt_save/close (niet bij block->buffer)


# ---------------------------
# SERVICE REGISTRATION
# ---------------------------
async def async_register_services(hass: HomeAssistant):

    hass.services.async_register(
        DOMAIN,
        "blockdt_write_buffer",
        async_blockdt_write_buffer,
    )

    hass.services.async_register(
        DOMAIN,
        "blockdt_update_field",
        async_blockdt_update_field,
    )

    _LOGGER.warning("BLOCKDT SERVICES REGISTERED")
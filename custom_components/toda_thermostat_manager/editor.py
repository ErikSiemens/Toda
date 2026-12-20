from __future__ import annotations
from homeassistant.core import HomeAssistant, ServiceCall
from copy import deepcopy
from .const import DOMAIN

# -------------------------
# DAG ENGINE
# -------------------------

def _t2m(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)

def _m2t(m: int) -> str:
    h = m // 60
    m = m % 60
    return f"{h:02d}:{m:02d}"

def _is_quarter(t: str) -> bool:
    try:
        h, m = t.split(":")
        m = int(m)
        return m in (0, 15, 30, 45)
    except:
        return False


def merge_block_into_day(blocks: list[dict], index: int, edited_block: dict) -> list[dict] | None:
    """Plaats edited_block op positie `index` en houd een dagvullend schema (00:00-24:00)."""
    if not isinstance(blocks, list) or index < 0 or index >= len(blocks):
        return None

    edited = deepcopy(edited_block)
    for key in ("start", "end"):
        if key not in edited:
            return None
    if not _is_quarter(edited["start"]) or not _is_quarter(edited["end"]):
        return None

    e_start = _t2m(edited["start"])
    e_end = _t2m(edited["end"])
    if e_end <= e_start:
        return None

    old = deepcopy(blocks[index])
    o_start = _t2m(old["start"])
    o_end = _t2m(old["end"])

    # Zijn er aangrenzende buren van het originele blok?
    has_prev = any(_t2m(b["end"]) == o_start for i, b in enumerate(blocks) if i != index)
    has_next = any(_t2m(b["start"]) == o_end for i, b in enumerate(blocks) if i != index)

    result: list[dict] = []

    # Restant van het originele blok: alleen waar GEEN aangrenzende buur de vrijgekomen ruimte opneemt.
    if o_start < e_start and not has_prev:
        left = deepcopy(old)
        left["end"] = _m2t(min(e_start, o_end))
        if _t2m(left["end"]) > _t2m(left["start"]):
            result.append(left)
    if o_end > e_end and not has_next:
        right = deepcopy(old)
        right["start"] = _m2t(max(e_end, o_start))
        if _t2m(right["end"]) > _t2m(right["start"]):
            result.append(right)

    inserted = False
    for i, b in enumerate(blocks):
        if i == index:
            continue
        b2 = deepcopy(b)
        bs = _t2m(b2["start"])
        be = _t2m(b2["end"])

        # Geen overlap met nieuw blok
        if be <= e_start or bs >= e_end:
            # Krimpen: aangrenzende buur schuift door tot het nieuwe blok
            if be == o_start and be < e_start:
                b2["end"] = _m2t(e_start)
            if bs == o_end and bs > e_end:
                b2["start"] = _m2t(e_end)
            bs = _t2m(b2["start"]); be = _t2m(b2["end"])
            if be > bs:
                result.append(b2)
            continue

        # Volledig bedekt door nieuw blok -> vervalt
        if bs >= e_start and be <= e_end:
            continue

        # Nieuw blok valt binnen bestaand blok -> splits bestaand in voor/na (zelfde instellingen)
        if bs < e_start and be > e_end:
            left = deepcopy(b2); left["end"] = _m2t(e_start)
            right = deepcopy(b2); right["start"] = _m2t(e_end)
            result.append(left)
            result.append(edited)
            result.append(right)
            inserted = True
            continue

        # Overlap aan voorkant van bestaand blok -> bestaand eindigt op start nieuw blok
        if bs < e_start < be:
            b2["end"] = _m2t(e_start)
            if _t2m(b2["end"]) > _t2m(b2["start"]):
                result.append(b2)
            continue

        # Overlap aan achterkant van bestaand blok -> bestaand start op einde nieuw blok
        if bs < e_end < be:
            b2["start"] = _m2t(e_end)
            if _t2m(b2["end"]) > _t2m(b2["start"]):
                result.append(b2)
            continue

    if not inserted:
        result.append(deepcopy(edited))

    result = [b for b in result if _t2m(b["end"]) > _t2m(b["start"])]
    result.sort(key=lambda b: _t2m(b["start"]))
    if not result:
        return None

    # Dagranden opvullen (altijd volledig schema)
    if _t2m(result[0]["start"]) > 0:
        result[0]["start"] = "00:00"
    if _t2m(result[-1]["end"]) < 1440:
        result[-1]["end"] = "24:00"

    # Interne gaten/overlap herstellen
    fixed = [deepcopy(result[0])]
    for b in result[1:]:
        cur = deepcopy(b)
        prev_end = _t2m(fixed[-1]["end"])
        cur_start = _t2m(cur["start"])
        if cur_start > prev_end:
            fixed[-1]["end"] = _m2t(cur_start)  # gat: vorig blok doortrekken
        elif cur_start < prev_end:
            cur["start"] = fixed[-1]["end"]
            if _t2m(cur["end"]) <= _t2m(cur["start"]):
                continue
        fixed.append(cur)
    fixed[-1]["end"] = "24:00"

    # Fuseer aangrenzende blokken met dezelfde eigenschappen
    def _same_props(a, b):
        return (
            a.get("temperature") == b.get("temperature")
            and (a.get("states") or {}) == (b.get("states") or {})
        )

    fused = [deepcopy(fixed[0])]
    for b in fixed[1:]:
        prev = fused[-1]
        if _t2m(prev["end"]) == _t2m(b["start"]) and _same_props(prev, b):
            prev["end"] = b["end"]
        else:
            fused.append(deepcopy(b))
    return fused


def normalize_day(blocks: list[dict]) -> list[dict]:
    if not blocks:
        return [{
            "start": "00:00",
            "end": "24:00",
            "temperature": 16
        }]

    blocks = sorted(blocks, key=lambda b: _t2m(b["start"]))
    fixed = []
    cursor = 0

    for b in blocks:
        if not _is_quarter(b["start"]) or not _is_quarter(b["end"]):
            continue

        start = _t2m(b["start"])
        end = _t2m(b["end"])

        if end <= start:
            continue

        if start < cursor:
            start = cursor

        if start > cursor:
            fixed.append({
                "start": _m2t(cursor),
                "end": _m2t(start),
                "temperature": b["temperature"]
            })

        fixed.append({
            "start": _m2t(start),
            "end": _m2t(end),
            "temperature": b["temperature"]
        })

        cursor = end

    if cursor < 1440:
        fixed.append({
            "start": _m2t(cursor),
            "end": "24:00",
            "temperature": fixed[-1]["temperature"] if fixed else 16
        })

    # fuseer aangrenzende blokken met dezelfde eigenschappen
    fused = []
    for b in fixed:
        if fused:
            prev = fused[-1]
            if (
                prev.get("end") == b.get("start")
                and prev.get("temperature") == b.get("temperature")
                and (prev.get("states") or {}) == (b.get("states") or {})
            ):
                prev["end"] = b["end"]
                continue
        fused.append(b)
    return fused

# -------------------------
# SERVICES
# -------------------------

def register_editor_services(
    hass: HomeAssistant,
    data: dict,
    ui: dict,
    get_schedule,
    mark_dirty,
    flush_store,
    push_selected_sensor,
):

    # -------------------------
    # selectie vanuit UI
    # -------------------------
    async def select_block(call: ServiceCall):
        climate = ui.get("selected_editor_climate")
        day = ui.get("selected_editor_day")
        idx = ui.get("selected_block_index")

        if climate is None or day is None or idx is None:
            return

        schedule = get_schedule()
        block = schedule["climates"][climate]["schedule"][day][idx]

#        # -------------------------
#        # PUSH NAAR BLOCKDT BUFFER SENSOR
#        # -------------------------
#        payload = {
#            "active": True,
#            "dirty": False,
#            "meta": {
#                "climate": climate,
#                "day": day,
#                "block_index": idx,
#            },
#            "block": {
#                "start": block.get("start"),
#                "end": block.get("end"),
#                "temperature": block.get("temperature"),
#                "states": deepcopy(block.get("states", {})),
#            }
#        }
#
#        hass.states.async_set(
#            "sensor.toda_blockdt_buffer",
#            "active",
#            payload
#        )
#        
    # -------------------------
    # APPLY VANUIT BUFFER
    # -------------------------
    async def apply_from_buffer(call: ServiceCall):
        state = hass.states.get("sensor.toda_blockdt_buffer")
        if not state:
            return

        payload = state.attributes or {}

        climate = payload.get("climate")
        idx = payload.get("index")
        block = payload.get("block")

        day = ui.get("selected_editor_day")

        if climate is None or idx is None or block is None or day is None:
            return

        schedule = get_schedule()

        daylist = schedule["climates"][climate]["schedule"][day]
        if idx < 0 or idx >= len(daylist):
            return

        daylist[idx] = deepcopy(block)

        # 🔁 forceer editor UI state rebuild
        ui["selected_block_data"] = deepcopy(block)
        ui["selected_block_states"] = schedule["climates"][climate].get("states", {})

        schedule["climates"][climate]["schedule"][day] = normalize_day(daylist)

        mark_dirty()
        await flush_store(force=True)

        await push_selected_sensor()

    # -------------------------
    # register services
    # -------------------------
    hass.services.async_register(DOMAIN, "editor_select_block", select_block)
    hass.services.async_register(DOMAIN, "editor_apply_from_buffer", apply_from_buffer)
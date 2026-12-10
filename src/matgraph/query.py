"""Request validation and result assembly.

Validation is exhaustive and total: the request must be a plain dict carrying
exactly the three documented keys, with a known quality name (checked by type
before the level lookup so an unhashable value such as a list cannot raise), an
integer floor inside ``[0, SCORE_MAX]`` (booleans are not integers here) and an
integer limit inside ``[1, LIMIT_MAX]``.  Anything else is refused before the
store, meter or statistics are touched, and :func:`pipeline.plan` turns the
refusal into ``{"ok": False, ...}`` instead of letting an exception escape.

Assembly walks the quality posting list rather than the whole table, keeps the
records that meet the score floor, orders the survivors best first (score
descending, graph name ascending as the stable tie break) and trims to the
limit.  On a cache miss one unit is charged per emitted hit; a cache hit serves
the stored answer for free, which is what makes warm replays cheap.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("quality", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request; never raises on bad input."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    quality = spec["quality"]
    # Type first: a list/dict/set quality is unhashable and would make the
    # membership test raise TypeError instead of yielding a clean refusal.
    if not isinstance(quality, str) or quality not in index_mod.LEVEL_BY_NAME:
        return False, "bad_quality"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int) or not 0 <= floor <= SCORE_MAX:
        return False, "bad_min_score"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["graph"],
        "quality": name,
        "score": int(score),
        "nodes": record["nodes"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for a validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["quality"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = index_mod.LEVEL_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return cached

    records = index["records"]
    rows = []
    for record_id in index["postings"][name]:
        record = records[record_id]
        score = index_mod.score_of(record, level)
        if score < floor:
            continue
        rows.append((score, record["graph"], record))
    # Stable sort: equal (score, graph) pairs keep posting/acceptance order,
    # which is exactly the ordering of the independent reference reader.
    rows.sort(key=lambda item: (-item[0], item[1]))
    hits = [_hit(record, name, score) for score, _graph, record in rows[:limit]]
    for _hit_charged in hits:
        meter.charge(1)
    cache.put(spec, hits)
    return hits

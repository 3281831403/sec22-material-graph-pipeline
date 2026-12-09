"""Request validation and result assembly.

Validation is exhaustive: the request must be a plain dict carrying exactly the
three documented keys, with a known quality, an integer floor inside
``[0, SCORE_MAX]`` and an integer limit inside ``[1, LIMIT_MAX]``.  Anything else
is refused before the store, meter or statistics are touched.

Assembly walks the quality posting list rather than the whole table, drops the
records that cannot meet the score floor, orders the survivors best first (graph
name breaks score ties) and trims to the limit.  On a cache miss one unit is
charged per emitted hit; a cache hit serves the stored answer for free, which is
what makes warm replays cheap.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("quality", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    if spec["quality"] not in index_mod.LEVEL_BY_NAME:
        return False, "bad_quality"
    floor = spec["min_score"]
    if not isinstance(floor, int) or isinstance(floor, bool) or not 0 <= floor <= SCORE_MAX:
        return False, "bad_min_score"
    limit = spec["limit"]
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= LIMIT_MAX:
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

    by_id = index["records"]
    rows = []
    for record_id in index["postings"][name]:
        record = by_id[record_id]
        score = index_mod.score_of(record, level)
        if score < floor:
            continue
        rows.append((score, record["graph"], record))
    rows.sort(key=lambda item: (-item[0], item[1]))
    hits = [_hit(record, name, score) for score, _name, record in rows[:limit]]
    for _hit_charged in hits:
        meter.charge(1)
    cache.put(spec, hits)
    return hits

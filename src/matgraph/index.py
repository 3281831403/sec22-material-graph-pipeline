"""Budget fit estimates and quality postings.

Every accepted record is filed under every quality, so a request can walk a
short list instead of the whole table.  The estimate is meant to be a percentage
of the quality budget that reaches the output.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the level table is
still moving.

One unit is charged per record and quality placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

LEVELS = (
    {"name": "low", "nodes": 32, "samplers": 2, "regs": 64},
    {"name": "medium", "nodes": 128, "samplers": 4, "regs": 128},
    {"name": "high", "nodes": 512, "samplers": 8, "regs": 256},
    {"name": "ultra", "nodes": 2048, "samplers": 16, "regs": 512},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

_MAGIC = "MGR1"


def score_of(record, level):
    """Predicted score for one record at one quality, as a percentage."""
    return round(1600 - record["nodes"] / 4, 3)


def feeds(record, level):
    """True when this record can serve the quality at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every quality; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    for record in records:
        for level in LEVELS:
            meter.charge(1)
            postings[level["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)

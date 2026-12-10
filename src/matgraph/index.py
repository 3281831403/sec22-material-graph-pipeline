"""Budget fit estimates and quality postings.

A record is filed under a quality only when it can actually serve that quality
(its nodes, samplers and regs all fit the level budget).  The predicted score is
a weighted percentage of the level budget, clamped to ``[0, 1000]`` and returned
as an int.

Serialisation uses a compact, self describing binary format.  It carries no wall
clock fields and no padding-dependent state, so the same index always produces
the same bytes and a serialize/deserialize round trip is byte identical.

One unit is charged per record that enters the schedule; the postings
themselves are built from the level table without extra accounting.
"""

from __future__ import annotations

import struct

from . import Meter
from .ingest import KIND_BY_NAME

LEVELS = (
    {"name": "low", "nodes": 32, "samplers": 2, "regs": 64},
    {"name": "medium", "nodes": 128, "samplers": 4, "regs": 128},
    {"name": "high", "nodes": 512, "samplers": 8, "regs": 256},
    {"name": "ultra", "nodes": 2048, "samplers": 16, "regs": 512},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

_MAGIC = b"MGR1"
_KIND_INDEX = {name: position for position, name in enumerate(KIND_BY_NAME)}
_KIND_NAMES = tuple(KIND_BY_NAME)
# uint16 nodes, uint8 samplers, uint16 regs, uint16 ms, uint8 level mask -> 8
# bytes, preceded by one uint8 name length and the UTF-8 name bytes and followed
# by one uint8 kind index.
_RECORD_HEADER = struct.Struct("<H B H H B")


def score_of(record, level):
    """Predicted score for one record at one quality, clamped to 1000."""
    node_use = record["nodes"] * 1000 // level["nodes"]
    sample_use = record["samplers"] * 1000 // level["samplers"]
    reg_use = record["regs"] * 1000 // level["regs"]
    score = (node_use * 5 + sample_use * 3 + reg_use * 2) // 10
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, level):
    """True when this record can serve the quality at all."""
    return (
        record["nodes"] <= level["nodes"]
        and record["samplers"] <= level["samplers"]
        and record["regs"] <= level["regs"]
    )


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every quality it can serve; one unit per record."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    for record in records:
        meter.charge(1)
        for level in LEVELS:
            if feeds(record, level):
                postings[level["name"]].append(record["id"])
    return _structure(records, postings)


def _mask_of(record):
    mask = 0
    for position, level in enumerate(LEVELS):
        if feeds(record, level):
            mask |= 1 << position
    return mask


def serialize(index):
    """Write the index out as deterministic bytes."""
    records = index["records"]
    chunks = [_MAGIC, struct.pack("<I", len(records))]
    for record in records:
        name = record["graph"].encode("utf-8")
        chunks.append(struct.pack("<B", len(name)))
        chunks.append(name)
        chunks.append(
            _RECORD_HEADER.pack(
                record["nodes"],
                record["samplers"],
                record["regs"],
                record["ms"],
                _mask_of(record),
            )
        )
        chunks.append(struct.pack("<B", _KIND_INDEX[record["model"]]))
    return b"".join(chunks)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not isinstance(data, (bytes, bytearray)) or bytes(data[:4]) != _MAGIC:
        raise ValueError("unknown index payload")
    data = bytes(data)
    offset = 4
    (count,) = struct.unpack_from("<I", data, offset)
    offset += 4
    records = []
    masks = []
    for _ in range(count):
        (name_len,) = struct.unpack_from("<B", data, offset)
        offset += 1
        name = data[offset:offset + name_len].decode("utf-8")
        offset += name_len
        nodes, samplers, regs, ms, mask = _RECORD_HEADER.unpack_from(data, offset)
        offset += _RECORD_HEADER.size
        (kind_pos,) = struct.unpack_from("<B", data, offset)
        offset += 1
        records.append(
            {
                "id": len(records),
                "graph": name,
                "model": _KIND_NAMES[kind_pos],
                "nodes": nodes,
                "samplers": samplers,
                "regs": regs,
                "ms": ms,
            }
        )
        masks.append(mask)
    if offset != len(data):
        raise ValueError("trailing index bytes")
    postings = {name: [] for name in LEVEL_NAMES}
    for record, mask in zip(records, masks):
        for position, level in enumerate(LEVELS):
            if mask & (1 << position):
                postings[level["name"]].append(record["id"])
    return _structure(records, postings)

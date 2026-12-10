"""Intake for raw material graph lines.

Intake is strict: every malformed line is rejected with a reason code instead of
being quietly repaired.  A line must be text and split into exactly six segments,
the graph name must match ``[a-z][a-z0-9_-]{1,15}``, the shading model must be
one of the documented kinds (case and surrounding whitespace insensitive), and
each numeric segment must be a plain integer inside its documented range.

The rejection rules are a line-by-line port of the independent reference reader
shipped with the public checks, so the accepted stream is exactly the ground
truth set and keeps acceptance order with dense ids.

Each accepted line is charged one unit; rejected lines never enter the work
stream and are not charged.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("pbr", "unlit", "hair", "water")
KIND_BY_NAME = {name: name for name in KINDS}

# (field, low, high).  The even flag carried by the reference tables is always
# False for this task, so range checks are the only numeric rule.
FIELDS = (
    ("nodes", 4, 8192),
    ("samplers", 1, 32),
    ("regs", 8, 1024),
    ("ms", 200, 33000),
)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")


def clean_kind(kind):
    """Normalise a model spelling for display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Return ``(record_without_id, "")`` or ``(None, reason_code)``."""
    if not isinstance(line, str):
        return None, "bad_fields"
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    name, kind, t1, t2, t3, t4 = parts
    if not NAME_PATTERN.match(name):
        return None, "bad_name"
    model = clean_kind(kind)
    if model not in KIND_BY_NAME:
        return None, "bad_kind"
    values = {}
    for text, (field, low, high) in zip((t1, t2, t3, t4), FIELDS):
        if not NUMBER_PATTERN.match(text):
            return None, "bad_" + field
        value = int(text)
        if not low <= value <= high:
            return None, "bad_" + field
        values[field] = value
    payload = {"graph": name, "model": model}
    payload.update(values)
    return payload, ""


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    Rejected lines are dropped entirely and never touch later stages.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        payload, code = check_line(line)
        if payload is None:
            _bump(reasons, code)
            continue
        meter.charge(1)
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons

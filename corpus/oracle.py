# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""An independent judge of a blend result.

Deliberately not ``freecad.blend.validate``: a benchmark that scores the tool with
the tool's own judgement audits nothing. This asks only what no one disputes.
"""


def faults(shape):
    """What is wrong with ``shape`` as a single solid. Empty means sound."""
    if shape is None or shape.isNull():
        return ["null shape"]
    found = []
    if not shape.isValid():
        found.append("BRepCheck invalid")
    if len(shape.Solids) != 1:
        found.append("%d solids" % len(shape.Solids))
    try:
        if shape.Volume <= 0:
            found.append("non-positive volume")
    except Exception:
        found.append("no volume")
    if not found:
        try:
            shape.check(True)
        except Exception as exc:
            found.append("BOP check: %s" % _first_error(str(exc)))
    return found


def _first_error(text):
    for line in text.splitlines():
        if line.strip().startswith("Error"):
            return line.strip()
    return text.strip().splitlines()[0] if text.strip() else "failed"

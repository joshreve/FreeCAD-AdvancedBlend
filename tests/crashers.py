# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Strategies that misbehave on purpose, for the isolation tests.

Imported only inside a worker process, by name.
"""


def segfault(shape, specs):
    """A real segmentation fault, like OCCT's in #1808 and #1822.

    Not ctypes.string_at(0): on Windows ctypes turns that into an OSError.
    """
    import faulthandler
    faulthandler._sigsegv()


def hang(shape, specs):
    import time
    time.sleep(3600)


def lies(shape, specs):
    """Hands back something the parent must not accept."""
    import Part
    return Part.makeBox(1, 1, 1)


def caught_fault(shape, specs):
    """What FreeCAD on Windows makes of an OCCT access violation: an exception,
    in a process that lives on (#1822 on 26.3)."""
    raise RuntimeError("Access violation")

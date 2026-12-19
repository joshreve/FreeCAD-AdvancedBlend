# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""freecad-blend: an advanced blend and fillet tool for FreeCAD.

Stock FreeCAD will hand back a silently invalid solid. On the installed build::

    b = Part.makeBox(10, 10, 10)
    b.makeFillet(6.0, b.Edges).isValid()   # -> False, and nothing is raised

So the first job of this addon is not exotic geometry, it is honesty: check
feasibility before building, validate properly afterwards, and when a blend
cannot be made, say which edge and why.

Imported on the App side; must not import any GUI module.
"""

__version__ = "0.1.0"

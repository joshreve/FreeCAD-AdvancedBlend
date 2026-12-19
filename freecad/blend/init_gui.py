# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Workbench registration for the blend tool.

The classname here must match <classname> in package.xml.
"""
import os

import FreeCADGui

import FreeCAD

ICONS = os.path.join(os.path.dirname(__file__), "resources", "icons")
TRANSLATE = FreeCAD.Qt.translate


class BlendWorkbench(FreeCADGui.Workbench):
    """Advanced blend and fillet tools."""

    MenuText = "Blend"
    ToolTip = TRANSLATE(
        "Blend", "Advanced blend and fillet tools, with honest failure reporting."
    )
    Icon = os.path.join(ICONS, "blend.svg")

    def Initialize(self):
        from freecad.blend import commands
        commands.register()
        self.appendToolbar("Blend", commands.COMMANDS)
        self.appendMenu("Blend", commands.COMMANDS)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(BlendWorkbench())

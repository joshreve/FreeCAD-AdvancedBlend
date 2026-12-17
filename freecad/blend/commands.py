"""GUI commands. The interesting behaviour is in strategies/feasibility/validate."""
import os

import FreeCADGui

import FreeCAD

ICONS = os.path.join(os.path.dirname(__file__), "resources", "icons")

COMMANDS = ["Blend_Fillet", "Blend_SelectChain", "Blend_MaxRadius"]


def _selected_edges():
    """Return ``(base_object, [edges])`` from the current selection."""
    for selection in FreeCADGui.Selection.getSelectionEx():
        edges = [s for s in selection.SubObjects if s.ShapeType == "Edge"]
        if edges:
            return selection.Object, edges
    return None, []


def _selected_names():
    """Return ``(base_object, ["EdgeN", ...])`` from the current selection."""
    for selection in FreeCADGui.Selection.getSelectionEx():
        names = [n for n in selection.SubElementNames if n.startswith("Edge")]
        if names:
            return selection.Object, names
    return None, []


class _Fillet:
    def GetResources(self):
        return {
            "MenuText": "Blend edges",
            "ToolTip": (
                "Fillet the selected edges, searching for a construction that "
                "produces a valid solid, and saying why when none does"
            ),
            "Pixmap": os.path.join(ICONS, "blend.svg"),
        }

    def IsActive(self):
        return bool(_selected_edges()[1]) and not FreeCADGui.Control.activeDialog()

    def Activated(self):
        from freecad.blend import panel

        base, names = _selected_names()
        if not names:
            return
        radius = FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Blend").GetFloat("DefaultRadius", 1.0)
        panel.open_for(base, names, radius)


class _SelectChain:
    """Grow the selection along every smooth join, as a rounded part needs."""

    def GetResources(self):
        return {
            "MenuText": "Select smooth run",
            "ToolTip": "Add every edge that continues the selected ones without a corner",
            "Pixmap": os.path.join(ICONS, "chain.svg"),
        }

    def IsActive(self):
        return bool(_selected_edges()[1])

    def Activated(self):
        from freecad.blend import geometry

        base, edges = _selected_edges()
        shape = base.Shape
        for edge in edges:
            for other in geometry.tangent_chain(shape, edge):
                for index, candidate in enumerate(shape.Edges, start=1):
                    if candidate.isSame(other):
                        FreeCADGui.Selection.addSelection(base, "Edge%d" % index)


class _MaxRadius:
    """Answer the question stock FreeCAD never answers: how big can this go?"""

    def GetResources(self):
        return {
            "MenuText": "Largest radius",
            "ToolTip": "Report the largest fillet radius the selected edges can take",
            "Pixmap": os.path.join(ICONS, "maxradius.svg"),
        }

    def IsActive(self):
        return bool(_selected_edges()[1])

    def Activated(self):
        from freecad.blend import feasibility

        base, edges = _selected_edges()
        if not edges:
            return
        for index, edge in enumerate(edges):
            FreeCAD.Console.PrintMessage(
                "Blend: edge %d can take up to %.3f mm.\n"
                % (index + 1, feasibility.max_radius(base.Shape, edge, edges))
            )


def register():
    FreeCADGui.addCommand("Blend_Fillet", _Fillet())
    FreeCADGui.addCommand("Blend_SelectChain", _SelectChain())
    FreeCADGui.addCommand("Blend_MaxRadius", _MaxRadius())

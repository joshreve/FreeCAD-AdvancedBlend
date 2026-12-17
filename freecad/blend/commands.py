"""GUI commands. The interesting behaviour is in strategies/feasibility/validate."""
import os

import FreeCADGui

import FreeCAD
from freecad.blend import feature, isolation, strategies

ICONS = os.path.join(os.path.dirname(__file__), "resources", "icons")

COMMANDS = ["Blend_Fillet", "Blend_MaxRadius"]


def _selected_edges():
    """Return ``(base_object, [edges])`` from the current selection."""
    for selection in FreeCADGui.Selection.getSelectionEx():
        edges = [s for s in selection.SubObjects if s.ShapeType == "Edge"]
        if edges:
            return selection.Object, edges
    return None, []


class _Fillet:
    def GetResources(self):
        return {
            "MenuText": "Blend edges",
            "ToolTip": (
                "Fillet the selected edges, searching for a construction that "
                "produces a valid solid"
            ),
            "Pixmap": os.path.join(ICONS, "blend.svg"),
        }

    def IsActive(self):
        return bool(_selected_edges()[1])

    def Activated(self):
        base, edges = _selected_edges()
        if not edges:
            return

        params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Blend")
        radius = params.GetFloat("DefaultRadius", 1.0)
        specs = [(edge, radius) for edge in edges]

        doc = FreeCAD.ActiveDocument
        doc.openTransaction("Blend edges")
        result, attempts = isolation.choose(
            base.Shape, specs, params.GetInt("Isolate", isolation.AUTO))

        if result is None:
            doc.abortTransaction()
            FreeCAD.Console.PrintError(strategies.explain(attempts) + "\n")
            return

        feature.write(doc, base, specs, attempts)
        doc.commitTransaction()

        verdict = attempts[-1].verdict
        for warning in verdict.metrics.get("warnings", []):
            FreeCAD.Console.PrintWarning("Blend: %s\n" % warning["reason"])
        if attempts[-1].name != strategies.ORDER[0].__name__:
            FreeCAD.Console.PrintMessage(
                "Blend: succeeded using the '%s' strategy after %d attempt(s).\n"
                % (attempts[-1].name, len(attempts))
            )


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
                % (index + 1, feasibility.max_radius(base.Shape, edge))
            )


def register():
    FreeCADGui.addCommand("Blend_Fillet", _Fillet())
    FreeCADGui.addCommand("Blend_MaxRadius", _MaxRadius())

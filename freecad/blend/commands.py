# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""GUI commands. The interesting behaviour is in strategies/feasibility/validate."""
import os

import FreeCAD
import FreeCADGui

ICONS = os.path.join(os.path.dirname(__file__), "resources", "icons")

COMMANDS = ["Blend_Fillet", "Blend_Chamfer", "Blend_Faces", "Blend_SelectChain",
            "Blend_MaxRadius", "Blend_ExpandToFeatures"]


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


def _selected_faces():
    """Return ``(base_object, ["FaceN", "FaceM"])`` when exactly two faces of
    one object are selected, else ``(None, [])``."""
    picked = [(s.Object, n) for s in FreeCADGui.Selection.getSelectionEx()
              for n in s.SubElementNames if n.startswith("Face")]
    if len(picked) == 2 and picked[0][0] is picked[1][0] and picked[0][1] != picked[1][1]:
        return picked[0][0], [picked[0][1], picked[1][1]]
    return None, []


class _Faces:
    def GetResources(self):
        return {
            "MenuText": "Blend faces",
            "ToolTip": (
                "Fillet between the two selected faces, which need not share an "
                "edge: the ball rolls on both, and what lies between them goes"
            ),
            "Pixmap": os.path.join(ICONS, "faceblend.svg"),
        }

    def IsActive(self):
        return bool(_selected_faces()[1]) and not FreeCADGui.Control.activeDialog()

    def Activated(self):
        from freecad.blend import face_panel

        base, names = _selected_faces()
        if not names:
            return
        radius = FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Blend").GetFloat("DefaultRadius", 1.0)
        face_panel.open_for(base, names, radius)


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


class _Chamfer(_Fillet):
    """The same panel, opened on chamfers."""

    def GetResources(self):
        return {
            "MenuText": "Chamfer edges",
            "ToolTip": (
                "Chamfer the selected edges: an equal distance, two distances or a "
                "distance and angle, checked before and after it is built"
            ),
            "Pixmap": os.path.join(ICONS, "chamfer.svg"),
        }

    def Activated(self):
        from freecad.blend import panel

        base, names = _selected_names()
        if not names:
            return
        distance = FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Blend").GetFloat("DefaultDistance", 1.0)
        panel.open_for(base, names, distance, panel.CHAMFER)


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
        from freecad.blend import diagnosis, feasibility

        base, edges = _selected_edges()
        if not edges:
            return
        specs = [(edge, 1.0) for edge in edges]
        for index, edge in enumerate(edges):
            fit = diagnosis.fit_radius(base.Shape, specs[index], specs)
            limit = fit if fit is not None else feasibility.max_radius(base.Shape, edge, edges)
            FreeCAD.Console.PrintMessage(
                "Blend: edge %d can take up to %.3f mm.\n" % (index + 1, limit))


class _ExpandToFeatures:
    """Swap an AdvancedBlend for stock features, for files shared with stock FreeCAD."""

    def GetResources(self):
        return {
            "MenuText": "Expand to stock features",
            "ToolTip": "Replace the selected advanced blend with a stock Part Fillet "
                       "(or Part Chamfer), where one builds the same result",
            "Pixmap": os.path.join(ICONS, "blend.svg"),
        }

    def _blend(self):
        from freecad.blend import advanced

        for obj in FreeCADGui.Selection.getSelection():
            if getattr(getattr(obj, "Proxy", None), "__class__", None) is advanced.AdvancedBlend:
                return obj
        return None

    def IsActive(self):
        return self._blend() is not None

    def Activated(self):
        from freecad.blend import feature

        blend = self._blend()
        doc = blend.Document
        doc.openTransaction("Expand blend")
        fillet, why = feature.expand(blend)
        doc.commitTransaction()
        if fillet is None:
            FreeCAD.Console.PrintWarning(
                "Blend: %s stays an advanced blend: %s.\n" % (blend.Label, why))
        elif fillet.TypeId in ("Part::Fillet", "Part::Chamfer"):
            FreeCAD.Console.PrintMessage(
                "Blend: %s is now a stock %s.\n" % (fillet.Label, fillet.TypeId[6:]))
        else:
            FreeCAD.Console.PrintMessage(
                "Blend: now stock features: %s fillets %s before %s.\n"
                % (fillet.Base.Label, fillet.Base.Base.Label, fillet.Label))


def register():
    FreeCADGui.addCommand("Blend_Fillet", _Fillet())
    FreeCADGui.addCommand("Blend_Chamfer", _Chamfer())
    FreeCADGui.addCommand("Blend_Faces", _Faces())
    FreeCADGui.addCommand("Blend_SelectChain", _SelectChain())
    FreeCADGui.addCommand("Blend_MaxRadius", _MaxRadius())
    FreeCADGui.addCommand("Blend_ExpandToFeatures", _ExpandToFeatures())

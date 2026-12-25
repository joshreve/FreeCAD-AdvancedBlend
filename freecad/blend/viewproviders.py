# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""View provider for AdvancedBlend: its icon, its base tucked under it, editing."""
import os

ICONS = os.path.join(os.path.dirname(__file__), "resources", "icons")


class ViewProviderAdvancedBlend:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        if getattr(getattr(self, "Object", None), "Kind", "") == "Face to face":
            return os.path.join(ICONS, "faceblend.svg")
        return os.path.join(ICONS, "blend.svg")

    def claimChildren(self):
        link = getattr(self.Object, "Edges", None)
        return [link[0]] if link and link[0] is not None else []

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return None
        from freecad.blend import advanced
        if advanced.is_faces(vobj.Object):
            from freecad.blend import face_panel
            face_panel.edit(vobj.Object)
            return True
        from freecad.blend import panel
        panel.edit(vobj.Object)
        return True

    def unsetEdit(self, vobj, mode=0):
        import FreeCADGui
        FreeCADGui.Control.closeDialog()
        return True

    def doubleClicked(self, vobj):
        vobj.Document.setEdit(vobj.Object.Name)
        return True

    def onDelete(self, vobj, subelements):
        for child in self.claimChildren():
            if child.ViewObject is not None:
                child.ViewObject.Visibility = True
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None

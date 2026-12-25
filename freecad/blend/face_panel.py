# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The task panel for a face-to-face blend: two faces, one size.

``FaceModel`` holds the request and checks it without Qt; ``FacePanel`` is
its face. OK writes an AdvancedBlend of kind "Face to face"
(``advanced.create_faces``), or rewrites the one being edited.
"""
from freecad.blend import geometry


class FaceModel:
    """Two faces of ``base`` (``names``, "FaceN") and the size asked for."""

    def __init__(self, base, names, radius=1.0):
        self.base = base
        self.names = list(names)
        self.radius = float(radius)
        self.section = geometry.CIRCULAR
        self.law_text = ""

    def faces(self):
        shape = self.base.Shape
        return [shape.getElement(name) for name in self.names]

    def size(self):
        """A radius, or a law: written ``t:radius, ...``, or G2."""
        law = geometry.Law.parse(self.law_text, self.section) if self.law_text.strip() else None
        if law is not None:
            return law
        if self.section == geometry.G2:
            return geometry.Law([(0.0, self.radius)], self.section)
        return self.radius

    def check(self):
        """``(ok, text)``, building the blend as OK would."""
        from freecad.blend import face_blend

        try:
            size = self.size()
        except ValueError as exc:
            return False, "The law does not read: %s." % exc
        result, message = face_blend.solve(self.base.Shape, self.faces(), size)
        return result is not None, message

    def write_to(self, blend):
        from freecad.blend import advanced

        blend.Edges = (self.base, list(self.names))
        advanced.write_face_size(blend, self.size())


class FacePanel:
    """Qt face of a :class:`FaceModel`. Created only with the GUI up."""

    SECTIONS = ((geometry.CIRCULAR, "Circular (rolling ball)"),
                (geometry.G2, "Smooth (G2, curvature-continuous)"))

    def __init__(self, model, blend=None):
        from PySide import QtWidgets

        self.model = model
        self.blend = blend
        self.form = QtWidgets.QWidget()
        self.form.setWindowTitle("Blend faces")
        layout = QtWidgets.QVBoxLayout(self.form)

        names = QtWidgets.QLabel("Between %s of %s" % (" and ".join(model.names),
                                                        model.base.Label))
        names.setObjectName("BlendFaceNames")
        names.setWordWrap(True)
        layout.addWidget(names)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Radius:"))
        self.radius = QtWidgets.QDoubleSpinBox()
        self.radius.setObjectName("BlendFaceRadius")
        self.radius.setDecimals(3)
        self.radius.setRange(0.001, 10000)
        self.radius.setSuffix(" mm")
        self.radius.setValue(model.radius)
        self.radius.valueChanged.connect(self._set_radius)
        row.addWidget(self.radius)
        layout.addLayout(row)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Cross-section:"))
        self.section = QtWidgets.QComboBox()
        self.section.setObjectName("BlendFaceSection")
        for key, label in self.SECTIONS:
            self.section.addItem(label, key)
        self.section.setCurrentIndex(1 if model.section == geometry.G2 else 0)
        self.section.currentIndexChanged.connect(self._set_section)
        row.addWidget(self.section)
        layout.addLayout(row)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Law (optional):"))
        self.law = QtWidgets.QLineEdit(model.law_text)
        self.law.setObjectName("BlendFaceLaw")
        self.law.setPlaceholderText(
            "t:radius, ... along the blend (round an axis: from the seam), e.g. 0:2, 0.5:3, 1:2")
        self.law.textChanged.connect(self._set_law)
        row.addWidget(self.law)
        layout.addLayout(row)

        button = QtWidgets.QPushButton("Check")
        button.setObjectName("BlendFaceCheck")
        button.clicked.connect(self.check)
        layout.addWidget(button)

        self.status = QtWidgets.QPlainTextEdit()
        self.status.setObjectName("BlendFaceStatus")
        self.status.setReadOnly(True)
        self.status.setMinimumHeight(80)
        layout.addWidget(self.status)
        if blend is not None and blend.Diagnostics:
            self.status.setPlainText(blend.Diagnostics)

    def _set_radius(self, value):
        self.model.radius = float(value)

    def _set_section(self, index):
        self.model.section = self.section.itemData(index)

    def _set_law(self, text):
        self.model.law_text = text

    def check(self):
        ok, text = self.model.check()
        self.status.setPlainText(text)
        return ok

    def getStandardButtons(self):
        from PySide import QtWidgets
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def accept(self):
        if not self.check():
            return False  # keep the panel open, with the reason showing
        doc = self.model.base.Document
        doc.openTransaction("Blend faces")
        if self.blend is None:
            from freecad.blend import advanced

            advanced.create_faces(doc, self.model.base, self.model.names, self.model.size())
        else:
            self.model.write_to(self.blend)
            doc.recompute()
        doc.commitTransaction()
        self._close()
        return True

    def reject(self):
        self._close()
        return True

    def _close(self):
        import FreeCADGui

        FreeCADGui.Control.closeDialog()
        if self.blend is not None:
            FreeCADGui.ActiveDocument.resetEdit()


def open_for(base, names, radius):
    import FreeCADGui

    panel = FacePanel(FaceModel(base, names, radius))
    FreeCADGui.Control.showDialog(panel)
    return panel


def model_for(blend):
    """A :class:`FaceModel` holding what a face-to-face AdvancedBlend asks."""
    from freecad.blend import advanced

    base, names = blend.Edges
    model = FaceModel(base, names, blend.Radii[0] if blend.Radii else 1.0)
    size = advanced.face_size(blend)
    if isinstance(size, geometry.Law):
        model.section = size.section
        if not all(abs(r - size.points[0][1]) < 1e-12 for _, r in size.points):
            model.law_text = size.format()
    return model


def edit(blend):
    import FreeCADGui

    panel = FacePanel(model_for(blend), blend)
    FreeCADGui.Control.showDialog(panel)
    return panel

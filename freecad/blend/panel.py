# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The blend panel: edges, radii, and why a blend fails.

``Model`` holds the rows and does the work, without Qt, so it is tested
headless. ``TaskPanel`` is the thin Qt face over it, shown in FreeCAD's task
view by the Blend command and when an AdvancedBlend is edited.
"""
from freecad.blend import feasibility, geometry


class Row:
    def __init__(self, name, edge, radius, end=None):
        self.name = name
        self.edge = edge
        self.radius = radius
        self.end = end  # None: constant
        self.law = None  # a geometry.Law's points, or None

    def spec(self, section=geometry.CIRCULAR):
        if self.law:
            return (self.edge, geometry.Law(self.law, section))
        end = self.radius if self.end is None else self.end
        if section == geometry.G2:
            return (self.edge, geometry.Law([(0.0, self.radius), (1.0, end)], section))
        if abs(end - self.radius) < 1e-12:
            return (self.edge, self.radius)
        return (self.edge, self.radius, end)

    @property
    def largest(self):
        if self.law:
            return max(r for _, r in self.law)
        return max(self.radius, self.end or 0)


class Model:
    """The edges being blended, on one base object."""

    def __init__(self, base, names, radius=1.0):
        self.base = base
        self.section = geometry.CIRCULAR
        self.accepted = ""  # an approximate bridge chosen from the suggestions
        self._last = None  # (request, Report) of the last check
        self._proven = {}  # shape hash -> {edge name: (radius that built, asked)}
        self.rows = []
        for name in names:
            self.add(name, radius)

    @property
    def shape(self):
        return self.base.Shape

    def _edge(self, name):
        return self.shape.Edges[int(name[4:]) - 1]

    def _name(self, edge):
        for index, candidate in enumerate(self.shape.Edges, start=1):
            if candidate.isSame(edge):
                return "Edge%d" % index
        raise ValueError("edge does not belong to the base object")

    def names(self):
        return [row.name for row in self.rows]

    def add(self, name, radius=None):
        if name in self.names() or not name.startswith("Edge"):
            return False
        if radius is None:
            radius = self.rows[-1].radius if self.rows else 1.0
        self.rows.append(Row(name, self._edge(name), radius))
        return True

    def remove(self, name):
        self.rows = [row for row in self.rows if row.name != name]

    def set_all(self, radius):
        for row in self.rows:
            row.radius = radius
            row.end = None
            row.law = None

    def add_chains(self):
        """Extend every row to its whole tangent chain. Returns the names added."""
        added = []
        for row in list(self.rows):
            for edge in geometry.tangent_chain(self.shape, row.edge):
                name = self._name(edge)
                if self.add(name, row.radius):
                    self.rows[-1].end = row.end
                    self.rows[-1].law = row.law
                    added.append(name)
        return added

    def specs(self):
        return [row.spec(self.section) for row in self.rows]

    def limits(self):
        """The largest radius each row can take, the edges taken together.

        Measured by the diagnosis (how far each contact line can move before it
        runs into something) where it can be, else pre-flight's bound from the
        neighbouring edges. Where a check found that even less builds (the room
        is there but OCCT fails: D6), what built instead (:meth:`learn`).
        """
        from freecad.blend import diagnosis

        specs = self.specs()
        others = [row.edge for row in self.rows]
        proven = self._proven.get(self.shape.hashCode(), {})
        limits = []
        for row, spec in zip(self.rows, specs, strict=True):
            fit = diagnosis.fit_radius(self.shape, spec, specs)
            limit = fit if fit is not None \
                else feasibility.max_radius(self.shape, row.edge, others)
            if row.name in proven:
                built, failed = proven[row.name]
                if fit is None or fit >= failed:
                    limit = min(limit, built) if limit else built
            limits.append(limit)
        return limits

    def learn(self, report):
        """Remember what a failed check found does build, for :meth:`limits`.
        True if it learned anything."""
        if report.ok or report.pending:
            return False
        learned = False
        asked = {row.name: row.largest for row in self.rows}
        proven = self._proven.setdefault(self.shape.hashCode(), {})
        for suggestion in report.suggestions:
            if suggestion.key != "fit":
                continue
            for i in suggestion.edges:
                if i < len(report.names):
                    name = report.names[i]
                    proven[name] = (geometry.largest(suggestion.specs[i]), asked.get(name, 0))
                    learned = True
        return learned

    def diagnose(self, failed=False):
        """Why each row does or does not fit: one line per row that does not."""
        from freecad.blend import diagnosis

        found = diagnosis.diagnose(self.shape, self.specs(), failed)
        return diagnosis.summary(found, self.names())

    def check(self, mode=None):
        """Solve as the blend would. Returns a :class:`Report`.

        When nothing exact can be built, the report carries the bridges'
        suggestions (``bridge.suggest``), for the person to choose from.
        """
        from freecad.blend import isolation

        mode = isolation.AUTO if mode is None else mode
        key = self._key(mode)
        if self._last is not None and self._last[0] == key:
            return self._last[1]  # OK straight after Check: do not solve twice
        report = self._check(mode)
        self._last = (key, report)
        return report

    def _key(self, mode):
        rows = [(r.name, r.radius, r.end, r.law) for r in self.rows]
        return repr((self.shape.hashCode(), rows, self.section, self.accepted, mode))

    def _check(self, mode):
        from freecad.blend import bridge, isolation, strategies, validate

        if not self.rows:
            return Report(None, [], [], "Pick at least one edge.")
        if self.accepted:
            chosen = bridge.accepted(self.shape, self.specs(), self.accepted)
            if chosen is None:
                return Report(None, [], self.names(),
                              "The accepted bridge (%s) no longer builds on this part."
                              % self.accepted)
            verdict = validate.validate(chosen.shape, source=self.shape)
            attempt = strategies.Attempt("accepted " + chosen.key, chosen.shape, verdict)
            return Report(chosen.shape, [attempt], self.names(), accepted=chosen)
        result, attempts = isolation.choose(self.shape, self.specs(), mode)
        if result is not None:
            return Report(result, attempts, self.names())
        why = self.diagnose(failed=True)
        if mode == isolation.NEVER:
            offered = bridge.suggest(self.shape, self.specs(), names=self.names())
        else:
            # Started, not waited for: the panel shows why first.
            offered = isolation.suggest_later(self.shape, self.specs(), names=self.names())
        return Report(result, attempts, self.names(), why=why, suggestions=offered)

    def apply(self, suggestion):
        """Take a suggestion: new radii for R5, a stored bridge for the rest."""
        if suggestion.key == "fit":
            for row, spec in zip(self.rows, suggestion.specs, strict=True):
                if geometry.is_law(spec):
                    row.law = list(spec[1].points)
                else:
                    row.law = None
                    row.radius = spec[1]
                    row.end = spec[2] if len(spec) > 2 else None
            self.accepted = ""
        else:
            self.accepted = suggestion.key

    def as_asked(self):
        self.accepted = ""

    def write_to(self, blend):
        """Store the rows on an AdvancedBlend (its next recompute builds them)."""
        blend.Edges = (self.base, self.names())
        blend.Radii = [row.radius for row in self.rows]
        blend.EndRadii = [row.end if row.end is not None else row.radius
                          for row in self.rows]
        blend.Laws = [geometry.Law(row.law).format() if row.law else ""
                      for row in self.rows]
        blend.Section = "Smooth (G2)" if self.section == geometry.G2 else "Circular"
        blend.Accept = self.accepted


class Report:
    """What a check found, worded for the person looking at it."""

    def __init__(self, result, attempts, names, message=None, why=(), suggestions=(),
                 accepted=None):
        self.result = result
        self.attempts = attempts
        self.names = names
        self._message = message
        self.why = list(why)
        # A list, or an isolation.Pending still being worked out.
        self._suggestions = suggestions if hasattr(suggestions, "ready") \
            else list(suggestions)
        self.accepted = accepted

    @property
    def pending(self):
        """True while the suggestions are still being looked for."""
        found = self._suggestions
        return hasattr(found, "ready") and not found.ready()

    @property
    def suggestions(self):
        """The suggestions, waiting for them if they are still on their way."""
        if hasattr(self._suggestions, "ready"):
            self._suggestions = self._suggestions.result()
        return self._suggestions

    @property
    def ok(self):
        return self.result is not None

    def offending(self):
        """Names of the edges pre-flight refused, to highlight."""
        if not self.attempts or self.attempts[0].name != "preflight":
            return []
        problems = self.attempts[0].verdict.metrics.get("problems", [])
        return sorted({self.names[p["edge"]] for p in problems}, key=_number)

    def text(self):
        if self.accepted is not None:
            return ("Works, with a bridge you accepted (%s):\n  %s\n"
                    "'Blend as asked' goes back to the radii in the table."
                    % (self.accepted.recipe, self.accepted.text))
        text = self._text()
        if self.why and not self.ok:
            text += "\nWhy:\n" + "\n".join("  " + line for line in self.why)
        if self.pending and not self.ok:
            text += "\nLooking for something that would work instead..."
        elif self.suggestions and not self.ok:
            text += "\nInstead, you could (pick one below, Preview, then Apply):\n"
            text += "\n".join("  %d. %s" % (i + 1, s.text)
                              for i, s in enumerate(self.suggestions))
        return text

    def _text(self):
        from freecad.blend import strategies

        if self._message:
            return self._message
        if self.ok:
            last = self.attempts[-1]
            lines = ["Works: a valid solid, built with '%s'." % last.name]
            earlier = ["  %s: %s" % (a.name, a.detail) for a in self.attempts[:-1]
                       if a.detail != "not applicable"]
            if earlier:
                lines += ["Before that:"] + earlier
            for warning in last.verdict.metrics.get("warnings", []):
                lines.append("Close to the limit: " + warning["reason"])
            return "\n".join(lines)
        if self.offending():
            lines = ["Too big for: " + ", ".join(self.offending())]
            groups = {}
            for problem in self.attempts[0].verdict.metrics.get("problems", []):
                if problem.get("max"):
                    key = "can take up to %.3f mm (asked %.3f)." % (
                        problem["max"], problem["radius"])
                else:
                    key = problem["reason"]
                groups.setdefault(key, []).append(self.names[problem["edge"]])
            for key, names in groups.items():
                names = sorted(names, key=_number)
                who = names[0] if len(names) == 1 else (
                    "All %d" % len(names) if len(names) == len(self.names)
                    else ", ".join(names))
                lines.append("  %s %s" % (who, key))
            return "\n".join(lines)
        return strategies.explain(self.attempts)


def _number(name):
    digits = "".join(c for c in name if c.isdigit())
    return int(digits) if digits else 0


class TaskPanel:
    """Qt face of the model. Created only with the GUI up."""

    COLUMNS = ("Edge", "Radius", "End radius", "Law (t:radius, ...)", "Up to")
    SECTIONS = ((geometry.CIRCULAR, "Circular (rolling ball)"),
                (geometry.G2, "Smooth (G2, curvature-continuous)"))

    def __init__(self, model, blend=None):
        from PySide import QtWidgets

        self.model = model
        self.blend = blend  # an AdvancedBlend being edited, or None
        self.form = QtWidgets.QWidget()
        self.form.setWindowTitle("Blend")
        layout = QtWidgets.QVBoxLayout(self.form)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Radius for all:"))
        self.all = QtWidgets.QDoubleSpinBox()
        self.all.setDecimals(3)
        self.all.setRange(0.001, 10000)
        self.all.setSuffix(" mm")
        self.all.setValue(model.rows[0].radius if model.rows else 1.0)
        self.all.valueChanged.connect(self._set_all)
        row.addWidget(self.all)
        layout.addLayout(row)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Cross-section:"))
        self.section = QtWidgets.QComboBox()
        self.section.setObjectName("BlendSection")
        for key, label in self.SECTIONS:
            self.section.addItem(label, key)
        self.section.setCurrentIndex(1 if model.section == geometry.G2 else 0)
        self.section.currentIndexChanged.connect(self._set_section)
        row.addWidget(self.section)
        layout.addLayout(row)

        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setObjectName("BlendEdges")
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._highlight_rows)
        layout.addWidget(self.table)

        buttons = QtWidgets.QHBoxLayout()
        for label, slot, name in (
            ("Add selected", self._add_selected, "BlendAddSelected"),
            ("Whole smooth run", self._add_chains, "BlendAddChain"),
            ("Remove", self._remove, "BlendRemove"),
            ("Check", self.check, "BlendCheck"),
        ):
            button = QtWidgets.QPushButton(label)
            button.setObjectName(name)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self.status = QtWidgets.QPlainTextEdit()
        self.status.setObjectName("BlendStatus")
        self.status.setReadOnly(True)
        self.status.setMinimumHeight(120)
        layout.addWidget(self.status)

        # Approximate bridges, offered when nothing exact builds.
        self.offers = QtWidgets.QGroupBox("Suggestions")
        self.offers.setObjectName("BlendOffers")
        offers = QtWidgets.QVBoxLayout(self.offers)
        self.suggestions = QtWidgets.QListWidget()
        self.suggestions.setObjectName("BlendSuggestions")
        self.suggestions.setWordWrap(True)
        self.suggestions.currentRowChanged.connect(self._preview)
        offers.addWidget(self.suggestions)
        buttons = QtWidgets.QHBoxLayout()
        for label, slot, name in (
            ("Preview", lambda: self._preview(self.suggestions.currentRow()), "BlendPreview"),
            ("Apply", self._apply, "BlendApply"),
            ("Blend as asked", self._as_asked, "BlendAsAsked"),
        ):
            button = QtWidgets.QPushButton(label)
            button.setObjectName(name)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        offers.addLayout(buttons)
        layout.addWidget(self.offers)
        self.offers.setVisible(bool(model.accepted))
        self._offered = []
        self._ghost = None
        self._waiting = None  # a Report whose suggestions are on their way

        self._filling = False
        self._fill()
        if blend is not None:
            # Edges are picked on the base, so show it while editing.
            self._swap_visibility(editing=True)
            if blend.Diagnostics:
                self.status.setPlainText(blend.Diagnostics)

    def _swap_visibility(self, editing):
        for obj, shown in ((self.model.base, editing), (self.blend, not editing)):
            view = getattr(obj, "ViewObject", None)
            if view is not None:
                view.Visibility = shown

    # --- table ---------------------------------------------------------------

    def _fill(self):
        from PySide import QtCore, QtWidgets

        self._filling = True
        limits = self.model.limits()
        self.table.setRowCount(len(self.model.rows))
        for i, (row, limit) in enumerate(zip(self.model.rows, limits, strict=True)):
            law = geometry.Law(row.law).format() if row.law else ""
            cells = (row.name, "%.3f" % row.radius,
                     "" if row.end is None else "%.3f" % row.end, law,
                     "%.3f" % limit)
            for column, text in enumerate(cells):
                item = QtWidgets.QTableWidgetItem(text)
                if column in (0, 4):
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                if column == 4 and row.largest > limit:
                    item.setForeground(QtCore.Qt.red)
                self.table.setItem(i, column, item)
        self.table.resizeColumnsToContents()
        self._filling = False

    def _edited(self, i, column):
        if self._filling or column not in (1, 2, 3):
            return
        text = self.table.item(i, column).text().strip()
        row = self.model.rows[i]
        if column == 3:
            try:
                law = geometry.Law.parse(text)
            except ValueError:
                self.status.setPlainText("A law is t:radius pairs, like 0:1, 0.5:3, 1:1.")
                law = None
            row.law = law.points if law else None
            self._fill()
            return
        try:
            value = float(text) if text else None
        except ValueError:
            value = None
        if column == 1 and value is not None and value > 0:
            row.radius = value
        elif column == 2:
            row.end = value if value is None or value > 0 else None
        self._fill()

    def _set_section(self, index):
        self.model.section = self.section.itemData(index)

    def _set_all(self, value):
        self.model.set_all(value)
        self._fill()

    # --- buttons -------------------------------------------------------------

    def _add_selected(self):
        import FreeCADGui

        for selection in FreeCADGui.Selection.getSelectionEx():
            if selection.Object == self.model.base:
                for name in selection.SubElementNames:
                    self.model.add(name)
        self._fill()

    def _add_chains(self):
        added = self.model.add_chains()
        self._fill()
        self.status.setPlainText(
            "Added %s." % ", ".join(added) if added else "Nothing more joins smoothly.")

    def _remove(self):
        names = {self.model.rows[i.row()].name for i in self.table.selectedIndexes()}
        for name in names:
            self.model.remove(name)
        self._fill()

    def _highlight_rows(self):
        names = [self.model.rows[i.row()].name for i in self.table.selectedIndexes()
                 if i.row() < len(self.model.rows)]
        self._select(sorted(set(names)))

    def _select(self, names):
        import FreeCADGui

        FreeCADGui.Selection.clearSelection()
        for name in names:
            FreeCADGui.Selection.addSelection(self.model.base, name)

    def check(self):
        report = self.model.check()
        self.status.setPlainText(report.text())
        if report.offending():
            self._select(report.offending())
        if report.pending:
            self._await(report)
        else:
            self._offer(report.suggestions)
            self._learn(report)
        return report

    def _learn(self, report):
        if self.model.learn(report):
            self._fill()

    def _await(self, report):
        """Fill in the suggestions when the worker has them, without blocking."""
        from PySide import QtCore

        self._offer([])
        self._waiting = report
        timer = QtCore.QTimer(self.form)
        timer.setInterval(150)

        def tick():
            if self._waiting is not report:
                timer.stop()  # a newer check took over
                return
            if report.pending:
                return
            timer.stop()
            self._waiting = None
            self.status.setPlainText(report.text())
            self._offer(report.suggestions)
            self._learn(report)

        timer.timeout.connect(tick)
        timer.start()

    # --- suggestions ---------------------------------------------------------

    def _offer(self, suggestions):
        self._clear_ghost()
        self._offered = list(suggestions)
        self.suggestions.clear()
        for suggestion in self._offered:
            self.suggestions.addItem("%s  %s" % (suggestion.recipe, suggestion.text))
        self.offers.setVisible(bool(self._offered) or bool(self.model.accepted))

    def _preview(self, index):
        """Ghost what the suggestion changes over the part, in the 3D view only."""
        from freecad.blend import bridge

        self._clear_ghost()
        if not 0 <= index < len(self._offered):
            return
        changed = bridge.bridge_shape(self._offered[index].shape, self.model.shape)
        if not changed.isNull():
            self._ghost = _ghost(changed)

    def _clear_ghost(self):
        if self._ghost is not None:
            _unghost(self._ghost)
            self._ghost = None

    def _apply(self):
        index = self.suggestions.currentRow()
        if not 0 <= index < len(self._offered):
            self.status.setPlainText("Pick a suggestion first.")
            return
        self.model.apply(self._offered[index])
        self._fill()
        self.check()

    def _as_asked(self):
        self.model.as_asked()
        self._fill()
        self.check()

    # --- task dialog ---------------------------------------------------------

    def getStandardButtons(self):
        from PySide import QtWidgets
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def accept(self):

        import FreeCAD

        report = self.check()
        if not report.ok:
            return False  # keep the panel open, with the reason showing
        doc = self.model.base.Document
        doc.openTransaction("Blend edges")
        if self.blend is None:
            from freecad.blend import feature

            native = FreeCAD.ParamGet(
                "User parameter:BaseApp/Preferences/Mod/Blend").GetBool("PreferNative", True)
            feature.write(doc, self.model.base, self.model.specs(), report.attempts,
                          native=native, accept=self.model.accepted)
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

        self._clear_ghost()
        self._waiting = None
        FreeCADGui.Control.closeDialog()
        if self.blend is not None:
            self._swap_visibility(editing=False)
            FreeCADGui.ActiveDocument.resetEdit()


def _ghost(shape):
    """Draw ``shape`` translucent in the active 3D view. Returns a handle."""
    try:
        import FreeCADGui
        from pivy import coin

        view = FreeCADGui.ActiveDocument.ActiveView
        reader = coin.SoInput()
        reader.setBuffer(shape.writeInventor())
        node = coin.SoDB.readAll(reader)
        if node is None:
            return None
        group = coin.SoSeparator()
        material = coin.SoMaterial()
        material.diffuseColor = (0.2, 0.8, 0.4)
        material.transparency = 0.45
        group.addChild(material)
        group.addChild(node)
        view.getSceneGraph().addChild(group)
        return view, group
    except Exception:
        return None


def _unghost(handle):
    try:
        view, group = handle
        view.getSceneGraph().removeChild(group)
    except Exception:
        pass


def open_for(base, names, radius):
    import FreeCADGui

    panel = TaskPanel(Model(base, names, radius))
    FreeCADGui.Control.showDialog(panel)
    return panel


def model_for(blend):
    """A :class:`Model` holding what an AdvancedBlend blends now.

    An edge the link lost upstream (``?Edge7``) is listed as the pieces its
    fingerprint finds, under their current names, so OK writes them back
    instead of forgetting it.
    """
    from freecad.blend import advanced

    base, names = blend.Edges
    try:
        found, _, _ = advanced.resolve(base.Shape, list(names), list(blend.Fingerprints))
    except RuntimeError:
        found = [(i, e) for i, n in enumerate(names)
                 if (e := advanced._by_name(base.Shape, n)) is not None]
    model = Model(base, [])
    ends = list(blend.EndRadii)
    laws = list(getattr(blend, "Laws", []))
    model.section = geometry.G2 if getattr(blend, "Section", "") == "Smooth (G2)" \
        else geometry.CIRCULAR
    for i, edge in found:
        if not model.add(model._name(edge)):
            continue
        row = model.rows[-1]
        if i < len(blend.Radii):
            row.radius = blend.Radii[i]
        if i < len(ends) and abs(ends[i] - row.radius) > 1e-12:
            row.end = ends[i]
        law = geometry.Law.parse(laws[i]) if i < len(laws) else None
        row.law = law.points if law else None
    model.accepted = getattr(blend, "Accept", "")
    return model


def edit(blend):
    import FreeCADGui

    panel = TaskPanel(model_for(blend), blend)
    FreeCADGui.Control.showDialog(panel)
    return panel

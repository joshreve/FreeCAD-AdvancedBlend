# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Headless FreeCAD test harness.

FreeCAD is imported as a module from its own interpreter, so these tests run
with no GUI. Point FREECAD_BIN at the install to override autodetection.
"""
import glob
import os
import subprocess
import sys

import pytest

_CANDIDATES = [
    r"C:\Program Files\FreeCAD 26.3\bin",
    r"C:\Program Files\FreeCAD 1.1\bin",
    "/usr/lib/freecad/lib",
    "/usr/lib/freecad-python3/lib",
]


def _freecad_bin():
    env = os.environ.get("FREECAD_BIN")
    if env:
        return env
    # Prefer the install whose interpreter is running us: a FreeCAD.pyd built
    # for another Python version will not load.
    exe_bin = os.path.dirname(os.path.realpath(getattr(sys, "_base_executable", sys.executable)))
    if os.path.isfile(os.path.join(exe_bin, "FreeCAD.pyd")):
        return exe_bin
    for path in _CANDIDATES:
        if os.path.isdir(path):
            return path
    for drive in "CDE":
        found = sorted(glob.glob(drive + r":\Program Files\FreeCAD*\bin"), reverse=True)
        if found:
            return found[0]
    return None


FREECAD_BIN = _freecad_bin()

# The repo root, so `freecad.blend` resolves, and this directory, so `fixtures` does.
_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(_HERE), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if FREECAD_BIN:
    if FREECAD_BIN not in sys.path:
        sys.path.insert(0, FREECAD_BIN)
    # FreeCAD.pyd resolves its DLLs relative to the bin directory; since Python
    # 3.8 that needs an explicit grant on Windows.
    if hasattr(os, "add_dll_directory") and os.path.isdir(FREECAD_BIN):
        os.add_dll_directory(FREECAD_BIN)

freecad = pytest.importorskip("FreeCAD", reason="FreeCAD not importable")


@pytest.fixture(autouse=True)
def _fresh_session(monkeypatch):
    """A kernel fault in one test must not isolate the tests after it."""
    from freecad.blend import isolation, strategies

    monkeypatch.setattr(strategies, "_faulted_in_session", False)
    monkeypatch.setattr(isolation, "_said", False)


@pytest.fixture
def doc():
    """A throwaway document, closed even if the test fails."""
    import FreeCAD
    d = FreeCAD.newDocument("test")
    try:
        yield d
    finally:
        FreeCAD.closeDocument(d.Name)


@pytest.fixture
def run_isolated(tmp_path):
    """Run a snippet in a fresh FreeCAD interpreter with the addon NOT importable.

    This is what makes the interchangeability tests honest: a document written by
    kids mode must survive being opened by a plain FreeCAD that has never seen
    this addon. Running in-process would let the addon's classes satisfy imports
    that a stranger's FreeCAD could not.
    """
    def _run(source, *args):
        script = tmp_path / "isolated.py"
        script.write_text(
            "import sys\nsys.path.insert(0, %r)\n" % FREECAD_BIN + source,
            encoding="utf-8",
        )
        exe = os.path.join(FREECAD_BIN, "python.exe")
        if not os.path.exists(exe):
            exe = os.path.join(FREECAD_BIN, "python")
        if not os.path.exists(exe):
            exe = sys.executable
        proc = subprocess.run(
            [exe, "-I", str(script), *[str(a) for a in args]],
            capture_output=True, text=True, timeout=300,
            cwd=FREECAD_BIN,
        )
        assert proc.returncode == 0, (
            "isolated run failed\nstdout:\n%s\nstderr:\n%s" % (proc.stdout, proc.stderr)
        )
        return proc.stdout
    return _run

# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Crash isolation: a kernel crash costs a worker, never the session."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def _box():
    import Part
    return Part.makeBox(10, 10, 10)


def test_isolated_solve_matches_the_in_process_one():
    from freecad.blend import isolation

    box = _box()
    specs = [(e, 1.0 + i % 3) for i, e in enumerate(box.Edges)]
    result, attempts = isolation.solve(box, specs)

    assert result is not None, attempts
    assert result.isValid() and len(result.Solids) == 1
    assert attempts[-1].name == "all_at_once" and attempts[-1].ok


def test_a_crash_is_recorded_and_the_next_strategy_runs():
    from freecad.blend import isolation

    box = _box()
    specs = [(e, 2.0) for e in box.Edges]
    result, attempts = isolation.solve(
        box, specs, strategies=["crashers:segfault", "all_at_once"], extra_paths=[HERE])

    assert attempts[0].name == "segfault"
    assert attempts[0].error == isolation.CRASHED
    assert result is not None and attempts[-1].name == "all_at_once"


def test_a_hang_is_killed():
    from freecad.blend import isolation

    box = _box()
    result, attempts = isolation.solve(
        box, [(box.Edges[0], 1.0)], strategies=["crashers:hang"],
        timeout=10, extra_paths=[HERE])

    assert result is None
    assert "timed out" in attempts[-1].error


def test_the_parent_validates_what_the_worker_sends_back():
    """The worker's validator is the same code, but trust nothing that crosses."""
    from freecad.blend import isolation

    box = _box()
    result, attempts = isolation.solve(
        box, [(box.Edges[0], 1.0)], strategies=["crashers:lies"], extra_paths=[HERE])
    assert result is None
    assert attempts and not attempts[-1].ok


def test_refusals_never_start_a_worker():
    from freecad.blend import isolation

    box = _box()
    result, attempts = isolation.solve(box, [(e, 6.0) for e in box.Edges])
    assert result is None and attempts[0].name == "preflight"


def test_risk_follows_the_preflight_limit():
    from freecad.blend import isolation

    box = _box()
    assert isolation.is_risky(box, [(e, 4.5) for e in box.Edges])
    assert not isolation.is_risky(box, [(e, 1.0) for e in box.Edges])


def test_auto_isolates_only_risky_requests(monkeypatch):
    from freecad.blend import isolation, strategies

    calls = []
    monkeypatch.setattr(isolation, "solve", lambda *a, **k: calls.append("worker") or (None, []))
    monkeypatch.setattr(strategies, "solve", lambda *a, **k: calls.append("here") or (None, []))
    box = _box()
    isolation.choose(box, [(e, 1.0) for e in box.Edges], isolation.AUTO)
    isolation.choose(box, [(e, 4.5) for e in box.Edges], isolation.AUTO)
    isolation.choose(box, [(e, 1.0) for e in box.Edges], isolation.ALWAYS)
    isolation.choose(box, [(e, 4.5) for e in box.Edges], isolation.NEVER)
    assert calls == ["here", "worker", "worker", "here"]


def test_a_radius_law_crosses_to_the_worker():
    from freecad.blend import isolation
    from freecad.blend.geometry import G2, Law

    box = _box()
    law = Law([(0, 1.0), (0.5, 2.5), (1, 1.0)], G2)
    result, attempts = isolation.solve(box, [(box.Edges[0], law)])

    assert result is not None, attempts
    assert attempts[-1].name == "surface_built"


def test_the_worker_stays_warm_between_requests():
    from freecad.blend import isolation

    box = _box()
    isolation.solve(box, [(box.Edges[0], 1.0)], strategies=["all_at_once"])
    first = isolation._worker_for().proc.pid
    isolation.solve(box, [(box.Edges[1], 1.0)], strategies=["all_at_once"])
    assert isolation._worker_for().proc.pid == first


def test_a_crashed_worker_is_replaced_on_the_next_request():
    from freecad.blend import isolation

    box = _box()
    isolation.solve(box, [(box.Edges[0], 1.0)], strategies=["crashers:segfault"],
                    extra_paths=[HERE])
    assert not isolation._worker_for([HERE]).alive
    result, attempts = isolation.solve(box, [(box.Edges[0], 1.0)],
                                       strategies=["all_at_once"], extra_paths=[HERE])
    assert result is not None and isolation._worker_for([HERE]).alive


def test_suggestions_cross_from_the_worker():
    from corpus import cases
    from freecad.blend import bridge, geometry, isolation

    shape, specs = cases.build("rib-top")[:2]
    here = bridge.suggest(shape, specs)
    there = isolation.suggest(shape, specs)
    assert [(s.recipe, s.key, s.text) for s in there] == \
        [(s.recipe, s.key, s.text) for s in here]
    for a, b in zip(here, there, strict=True):
        assert abs(a.shape.Volume - b.shape.Volume) < 1e-6
        assert [geometry.radii(x) for x in a.specs] == [geometry.radii(x) for x in b.specs]


def test_a_caught_access_violation_kills_the_worker_and_the_next_one_goes_on():
    from freecad.blend import isolation

    box = _box()
    result, attempts = isolation.solve(
        box, [(box.Edges[0], 1.0)], strategies=["crashers:caught_fault", "all_at_once"],
        extra_paths=[HERE])
    assert attempts[0].name == "caught_fault" and attempts[0].error == isolation.CRASHED
    assert result is not None and attempts[-1].name == "all_at_once"


def test_in_process_a_fault_stops_the_search_and_auto_moves_it_to_a_worker(monkeypatch):
    import sys

    from freecad.blend import isolation, strategies

    sys.path.insert(0, HERE)
    import crashers

    def fault(shape, specs):
        return crashers.caught_fault(shape, specs)

    box = _box()
    specs = [(box.Edges[0], 1.0)]
    result, attempts = strategies.solve(box, specs, strategies=[fault, strategies.all_at_once])
    assert result is None and attempts[-1].error == strategies.FAULTED
    monkeypatch.setattr(strategies, "_faulted_in_session", False)  # a new session

    sent = []
    monkeypatch.setattr(strategies, "ORDER", (fault, strategies.all_at_once))
    monkeypatch.setattr(isolation, "solve",
                        lambda s, sp, strategies, preflight: sent.append(strategies) or (s, []))
    isolation.choose(box, specs, isolation.AUTO)
    assert sent == [[strategies.all_at_once]]


def test_after_a_fault_auto_isolates_the_rest_of_the_session(monkeypatch):
    """Issue #19: the process that ran a faulting call is not trusted again."""
    import sys

    from freecad.blend import isolation, strategies

    sys.path.insert(0, HERE)
    import crashers

    box = _box()
    specs = [(box.Edges[0], 1.0)]
    sent = []
    monkeypatch.setattr(isolation, "solve",
                        lambda s, sp, strategies=None, preflight=True:
                        sent.append(strategies) or (s, []))
    warned = []
    import FreeCAD
    monkeypatch.setattr(FreeCAD.Console, "PrintWarning", warned.append)

    isolation.choose(box, specs, isolation.AUTO)
    assert sent == []  # a plain request, in this process

    monkeypatch.setattr(strategies, "ORDER", (crashers.caught_fault, strategies.all_at_once))
    isolation.choose(box, specs, isolation.AUTO)
    assert strategies.faulted_in_session() and len(warned) == 1

    monkeypatch.setattr(strategies, "ORDER", strategies.PLAIN)
    sent.clear()
    isolation.choose(box, specs, isolation.AUTO)
    assert sent == [None]  # the whole request, to the worker
    isolation.choose(box, specs, isolation.AUTO)
    assert len(warned) == 1  # said once

    sent.clear()
    isolation.choose(box, specs, isolation.NEVER)
    assert sent == []  # "never" still means never


def test_suggestions_do_not_swallow_a_fault(monkeypatch):
    import pytest

    from corpus import cases
    from freecad.blend import bridge, geometry

    def fault(*args):
        raise RuntimeError("Access violation")

    monkeypatch.setattr(bridge, "suggest_partial", fault)
    shape, specs = cases.build("rib-top")[:2]
    with pytest.raises(geometry.KernelFault):
        bridge.suggest(shape, specs)

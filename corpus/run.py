# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Score the corpus against stock FreeCAD and against the solver.

    python -I corpus/run.py [--write] [--chamfer] [case ...]

Every case runs twice, stock and ours, each in its own process: an OCCT crash
takes down one worker and is recorded as CRASH, not the whole run. Results are
judged by ``corpus/oracle.py``, never by the tool's own validator.

The number that matters is not how many cases build, but how many build
*correctly* - and how many bad results are caught rather than handed back.
``--write`` records the table in ``corpus/RESULTS.md``.

``--chamfer`` runs every case as a stock ``Part::Chamfer`` instead, its
distance the case's radius, beside stock's fillet of the same edges: the
baseline for chamfers, measured before the tool makes them. ``--write`` then
records it in ``corpus/CHAMFER-RESULTS.md``.
"""
import concurrent.futures
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

TIMEOUT = 300
CRASH = "CRASH"
ERROR = "ERROR"
TIMED_OUT = "TIMEOUT"


def score(name, mode):
    """Run one worker. Returns its result dict, with ``outcome`` added.

    For a case that does not fit as asked, a valid result must also come from
    one of the treatments the case accepts, or it is WRONG-TREATMENT: valid,
    but not a right answer (a hole filled in, say, when the case wants it
    kept).
    """
    try:
        proc = subprocess.run(
            [sys.executable, "-I", os.path.join(HERE, "worker.py"), name, mode],
            capture_output=True, text=True, timeout=TIMEOUT, cwd=ROOT,
        )
    except subprocess.TimeoutExpired:
        return {"outcome": TIMED_OUT}
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            result = json.loads(line[len("RESULT "):])
            if mode == "checks-chamfer":
                result["outcome"] = _checks_outcome(result)
                return result
            result["outcome"] = _outcome("ours" if mode.startswith("ours") else mode, result)
            if mode.startswith("ours"):
                result["outcome"] = _judge_treatment(name, result, mode == "ours-chamfer")
            return result
    tail = (proc.stderr or proc.stdout).strip().splitlines()
    # A Python traceback is a bug in the corpus or the tool; anything else that
    # ends a worker without a result is the kernel going down.
    outcome = ERROR if "Traceback" in proc.stderr else CRASH
    return {"outcome": outcome, "exit": proc.returncode, "error": tail[-1] if tail else ""}


def _outcome(mode, result):
    """Stock's outcome (``stock``, ``stock-chamfer``) or the tool's (``ours``)."""
    mode = "stock" if mode.startswith("stock") else mode
    detail = result["detail"]
    if "faults" not in result:  # nothing was produced
        if detail == "not expressible":
            return "n/a"
        if detail == "fault":
            # FreeCAD caught the kernel's access violation; elsewhere (Linux,
            # or in a less lucky spot) it takes the process down.
            return CRASH
        return "failed" if mode == "stock" else detail
    if result["faults"]:
        return "SILENTLY-INVALID" if mode == "stock" else "RETURNED-INVALID"
    return "valid" if mode == "stock" else "valid (%s)" % detail


def _checks_outcome(result):
    """What this tool's checks make of a chamfer: refused up front, or stock's
    result accepted or rejected by the validator."""
    if result["detail"] == "not expressible":
        return "n/a"
    if result.get("refused"):
        return "refused"
    if "accepted" not in result:
        return "no result"
    return "accepted" if result["accepted"] else "rejected"


def _judge_treatment(name, result, chamfer=False):
    from corpus import cases

    case = cases.CASES[cases.names().index(name)]
    overflow, accepts = case.labels(chamfer)
    outcome = result["outcome"]
    offered = result.get("suggestions") or []
    if any(s["faults"] for s in offered):
        return "SUGGESTED-INVALID (%s)" % ", ".join(s["recipe"] for s in offered if s["faults"])
    if offered and not outcome.startswith("valid"):
        good = sorted({s["recipe"] for s in offered if s["recipe"] in accepts})
        if good:
            return "suggested (%s)" % ", ".join(good)
        return "%s; offered %s" % (outcome, ", ".join(sorted({s["recipe"] for s in offered})))
    if not overflow or not outcome.startswith("valid"):
        return outcome
    treatment = result.get("treatment") or ""
    if not treatment:
        # Built as asked by an ordinary strategy: right wherever an exact
        # answer is (the blend asked for, as if modelled before the feature).
        if any(t in accepts for t in ("R1", "R2", "R3")):
            return outcome
        return "WRONG-TREATMENT (as asked)"
    if treatment not in accepts:
        return "WRONG-TREATMENT (%s)" % treatment
    return outcome


def run(names, jobs=None):
    jobs = jobs or max(2, (os.cpu_count() or 4) // 2)
    work = [(n, m) for n in names for m in ("stock", "ours")]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        results = dict(zip(work, pool.map(lambda w: score(*w), work), strict=True))
    return [(n, results[(n, "stock")], results[(n, "ours")]) for n in names]


def summary(rows):
    from corpus import cases

    def count(test, among=rows):
        return sum(1 for row in among if test(row[1]["outcome"], row[2]["outcome"]))

    labelled = {case.name for case in cases.CASES if case.overflow}
    overflow = [row for row in rows if row[0] in labelled]

    def bad(stock):
        return stock in ("SILENTLY-INVALID", CRASH)

    silent = count(lambda s, o: s == "SILENTLY-INVALID")
    crashes = count(lambda s, o: s == CRASH)
    return {
        "cases": len(rows),
        "stock silently invalid": silent,
        "stock crashed": crashes,
        "stock failed loudly": count(lambda s, o: s == "failed"),
        "bad stock results caught": count(
            lambda s, o: bad(s) and not o.startswith("valid") and o != "RETURNED-INVALID"),
        "bad stock results rescued": count(lambda s, o: bad(s) and o.startswith("valid")),
        "stock failures rescued": count(lambda s, o: s == "failed" and o.startswith("valid")),
        "beyond stock, built": count(lambda s, o: s == "n/a" and o.startswith("valid")),
        "beyond stock, refused": count(lambda s, o: s == "n/a" and not o.startswith("valid")),
        "false refusals": count(lambda s, o: s == "valid" and not o.startswith("valid")),
        "overflow cases": len(overflow),
        "overflow rescued": count(lambda s, o: o.startswith("valid"), overflow),
        "overflow offered a suggestion": count(lambda s, o: o.startswith("suggest"), overflow),
        "wrong treatment": count(lambda s, o: o.startswith("WRONG-TREATMENT")),
        "returned invalid": count(lambda s, o: o == "RETURNED-INVALID"),
        "suggested invalid": count(lambda s, o: o.startswith("SUGGESTED-INVALID")),
        "crashed": count(lambda s, o: o in (CRASH, TIMED_OUT)),
        "worker errors": count(lambda s, o: ERROR in (s, o)),
    }


def table(rows):
    width = max(len(r[0]) for r in rows)
    lines = [
        "%-*s  %-18s  %s" % (width, "case", "stock FreeCAD", "freecad-blend"),
        "%-*s  %-18s  %s" % (width, "-" * width, "-" * 18, "-" * 34),
    ]
    for name, stock, ours in rows:
        lines.append("%-*s  %-18s  %s" % (width, name, stock["outcome"], ours["outcome"]))
    return lines


def _freecad_version():
    proc = subprocess.run(
        [sys.executable, "-I", "-c",
         "import os, sys\n"
         "if os.environ.get('FREECAD_BIN'): sys.path.append(os.environ['FREECAD_BIN'])\n"
         "import FreeCAD; print('.'.join(FreeCAD.Version()[:3]))"],
        capture_output=True, text=True, cwd=ROOT,
    )
    return proc.stdout.strip() or "unknown"


def write(rows, totals, seconds):
    lines = [
        "# Corpus results",
        "",
        "Written by `python -I corpus/run.py --write` against FreeCAD %s, in %.0f s."
        % (_freecad_version(), seconds),
        "Stock is a `Part::Fillet` feature; both columns are judged by",
        "`corpus/oracle.py` (BRepCheck, one solid, positive volume, BOP check).",
        "",
        "| | |", "|---|---|",
    ]
    lines += ["| %s | %d |" % (k, v) for k, v in totals.items()]
    lines += ["", "```"] + table(rows) + ["```", ""]
    with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8") as out:
        out.write("\n".join(lines))


def run_chamfers(names, jobs=None):
    jobs = jobs or max(2, (os.cpu_count() or 4) // 2)
    modes = ("stock", "stock-chamfer", "checks-chamfer", "ours-chamfer")
    work = [(n, m) for n in names for m in modes]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        results = dict(zip(work, pool.map(lambda w: score(*w), work), strict=True))
    return [(n,) + tuple(results[(n, m)] for m in modes) for n in names]


def chamfer_summary(rows):
    """How stock's chamfers fare, where they part from its fillets, and what
    this tool's checks make of them."""
    from corpus import cases

    def count(test):
        return sum(1 for _name, fillet, chamfer, _checks, _ours in rows
                   if test(fillet["outcome"], chamfer["outcome"]))

    def judged(test):
        return sum(1 for _name, _fillet, chamfer, checks, _ours in rows
                   if test(chamfer["outcome"], checks["outcome"]))

    def made(test, among=rows):
        return sum(1 for _name, _fillet, chamfer, _checks, ours in among
                   if test(chamfer["outcome"], ours["outcome"]))

    def bad(chamfer):
        return chamfer in ("SILENTLY-INVALID", CRASH)

    labelled = {case.name for case in cases.CASES if case.labels(True)[0]}
    overflow = [row for row in rows if row[0] in labelled]

    return {
        "cases": len(rows),
        "stock chamfer valid": count(lambda f, c: c == "valid"),
        "stock chamfer silently invalid": count(lambda f, c: c == "SILENTLY-INVALID"),
        "stock chamfer crashed": count(lambda f, c: c in (CRASH, TIMED_OUT)),
        "stock chamfer failed loudly": count(lambda f, c: c == "failed"),
        "not expressible (a law)": count(lambda f, c: c == "n/a"),
        "fillet valid, chamfer not": count(lambda f, c: f == "valid" and c != "valid"),
        "chamfer valid, fillet not": count(lambda f, c: c == "valid" and f != "valid"),
        "bad stock chamfers caught (refused or rejected)": judged(
            lambda c, k: bad(c) and k in ("refused", "rejected")),
        "bad stock chamfers accepted": judged(lambda c, k: bad(c) and k == "accepted"),
        "good stock chamfers refused up front": judged(
            lambda c, k: c == "valid" and k == "refused"),
        "good stock chamfers rejected": judged(lambda c, k: c == "valid" and k == "rejected"),
        "made: valid": made(lambda c, o: o.startswith("valid")),
        "made: stock failures rescued": made(lambda c, o: c == "failed" and o.startswith("valid")),
        "made: bad stock chamfers rescued": made(lambda c, o: bad(c) and o.startswith("valid")),
        "made: bad stock chamfers caught": made(
            lambda c, o: bad(c) and not o.startswith("valid") and o != "RETURNED-INVALID"),
        "made: beyond stock (varying), built": made(
            lambda c, o: c == "n/a" and o.startswith("valid")),
        "made: beyond stock (varying), refused": made(
            lambda c, o: c == "n/a" and not o.startswith("valid")),
        "made: false refusals": made(lambda c, o: c == "valid" and not o.startswith("valid")),
        "made: overflow cases": len(overflow),
        "made: overflow rescued": made(lambda c, o: o.startswith("valid"), overflow),
        "made: overflow offered a suggestion": made(
            lambda c, o: o.startswith("suggest"), overflow),
        "made: wrong treatment": made(lambda c, o: o.startswith("WRONG-TREATMENT")),
        "made: returned invalid": made(lambda c, o: o == "RETURNED-INVALID"),
        "made: suggested invalid": made(lambda c, o: o.startswith("SUGGESTED-INVALID")),
        "made: crashed": made(lambda c, o: o in (CRASH, TIMED_OUT)),
        "worker errors": sum(1 for row in rows
                             if any(r["outcome"] == ERROR for r in row[1:])),
    }


#: The chamfer run fails when any of these is not 0.
CHAMFER_FAILURES = (
    "worker errors", "bad stock chamfers accepted", "good stock chamfers refused up front",
    "good stock chamfers rejected", "made: false refusals", "made: wrong treatment",
    "made: returned invalid", "made: suggested invalid", "made: crashed",
)


def chamfer_table(rows):
    width = max(len(r[0]) for r in rows)
    lines = [
        "%-*s  %-18s  %-18s  %-10s  %s" % (width, "case", "stock fillet", "stock chamfer",
                                           "checks", "freecad-blend chamfer"),
        "%-*s  %-18s  %-18s  %-10s  %s" % (width, "-" * width, "-" * 18, "-" * 18,
                                           "-" * 10, "-" * 30),
    ]
    for name, fillet, chamfer, checks, ours in rows:
        lines.append("%-*s  %-18s  %-18s  %-10s  %s" % (
            width, name, fillet["outcome"], chamfer["outcome"], checks["outcome"],
            ours["outcome"]))
    return lines


def write_chamfers(rows, totals, seconds):
    lines = [
        "# Corpus results: chamfers",
        "",
        "Written by `python -I corpus/run.py --chamfer --write` against FreeCAD %s, in %.0f s."
        % (_freecad_version(), seconds),
        "Every case as a stock `Part::Chamfer`, its distance the case's radius,",
        "beside a stock `Part::Fillet` of the same edges; both judged by",
        "`corpus/oracle.py`. *checks* is what this tool's pre-flight and",
        "validator make of stock's chamfer: refused up front, or its result",
        "accepted or rejected. *freecad-blend chamfer* is the chamfer this tool",
        "makes, judged as its fillets are: a radius law or taper is a chamfer",
        "whose distance follows it (stock has none), and a case that does not",
        "fit as asked is judged by its chamfer labels (`Case.labels`).",
        "",
        "| | |", "|---|---|",
    ]
    lines += ["| %s | %d |" % (k, v) for k, v in totals.items()]
    lines += ["", "```"] + chamfer_table(rows) + ["```", ""]
    with open(os.path.join(HERE, "CHAMFER-RESULTS.md"), "w", encoding="utf-8") as out:
        out.write("\n".join(lines))


def main_chamfers(names, argv):
    started = time.time()
    rows = run_chamfers(names)
    seconds = time.time() - started
    print()
    print("\n".join(chamfer_table(rows)))
    totals = chamfer_summary(rows)
    print()
    for key, value in totals.items():
        print("%-30s %d" % (key, value))
    for name, fillet, chamfer, checks, ours in rows:
        for label, result in (("fillet", fillet), ("chamfer", chamfer), ("made", ours)):
            if result.get("faults") or result["outcome"] in (CRASH, ERROR):
                print("  %s / %s: %s" % (
                    name, label, "; ".join(result.get("faults") or [result.get("error", "")])))
        if checks["outcome"] == "rejected" or checks["outcome"] == ERROR:
            print("  %s / checks: %s" % (
                name, "; ".join(checks.get("reasons") or [checks.get("error", "")])))
    if "--write" in argv:
        write_chamfers(rows, totals, seconds)
    return 1 if any(totals[key] for key in CHAMFER_FAILURES) else 0


def main(argv):
    from corpus import cases

    names = [a for a in argv if not a.startswith("--")] or cases.names()
    if "--chamfer" in argv:
        return main_chamfers(names, argv)
    started = time.time()
    rows = run(names)
    seconds = time.time() - started

    print()
    print("\n".join(table(rows)))
    totals = summary(rows)
    print()
    for key, value in totals.items():
        print("%-30s %d" % (key, value))
    for name, stock, ours in rows:
        for label, result in (("stock", stock), ("ours", ours)):
            if result.get("faults") or result["outcome"] in (CRASH, ERROR):
                print("  %s / %s: %s" % (
                    name, label, "; ".join(result.get("faults") or [result.get("error", "")])))

    if "--write" in argv:
        write(rows, totals, seconds)
    failed = (totals["returned invalid"] or totals["worker errors"] or totals["wrong treatment"]
              or totals["suggested invalid"])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

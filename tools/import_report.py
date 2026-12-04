#!/usr/bin/env python3
"""Import a ModCheck HTML report bundle into the Hugo site.

The bundle is ModCheck's HtmlReports folder: index.html, batch_NNN.html, data/ and
report_state.json. This script

  * writes data/testreport.json: the run metadata from index.html and one entry per
    case (model, batch page, checks), from report_state.json; the Hugo templates and
    the content adapter content/tests/_content.gotmpl render the report from it;
  * copies the HTML pages and data/ to static/tests/modcheck/, unchanged, for the
    plots ModCheck draws.

Local paths are dropped from the data (the funnel_dir field). Only the Python
standard library is used.

Usage: import_report.py --bundle <HtmlReports> --site <site root>
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import shutil
import sys
from pathlib import Path

DROP_FIELDS = {"funnel_dir", "report (on FAIL)"}
# error and tolerance fields that decide the verdict, per ModCheck check mode
MODE_FIELDS = {
    "funnel": ("max funnel error", "tolerance"),
    "steady_state": ("endpoint_error", "endpoint_tolerance"),
    "integral_abs": ("integral_error", "integral_tolerance"),
    "integral_signed": ("integral_error", "integral_tolerance"),
    "linear": ("lin_error", "lin_tolerance"),
}


def num(v):
    """v as a finite float, else None."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def tol_text(row):
    """The check's tolerance with what it is a fraction of, worded as ModCheck's report does:
    one `tolerance` setting gives different absolute limits per check mode. Funnel: the funnel's
    half-width is tolerance x the reference's range (the error is how far the result leaves the
    funnel). Steady state: tolerance x the reference end value, floored for an end value near 0."""
    mode, frac = row.get("check_mode"), num(row.get("tolerance"))
    pct = f"{frac * 100:.3g} %" if frac is not None else ""
    if mode == "funnel" and frac is not None:
        return f"funnel \u00b1{pct} of range"
    if mode == "steady_state":
        atol, end = num(row.get("endpoint_tolerance")), num(row.get("ref_endpoint"))
        if atol is None:
            return ""
        if frac is not None and end is not None and atol <= frac * abs(end) * (1 + 1e-6):   # the report state rounds to ~10 digits
            return f"{atol:.4g} ({pct} of end value)"
        return f"{atol:.4g} (floor: end value near 0)"
    tol = num(row.get(MODE_FIELDS.get(mode, (None, None))[1]))
    return f"{tol:.4g}" if tol is not None else ""


LOCAL_PATH = re.compile(r"([A-Za-z]:\\|/home/|/Users/|\\\\)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, type=Path)
    ap.add_argument("--exclude", type=Path, help="file of classes left off the site (exclude.txt)")
    ap.add_argument("--site", required=True, type=Path)
    a = ap.parse_args()

    state = json.loads((a.bundle / "report_state.json").read_text(encoding="utf-8"))
    if state.get("schema") != 1:
        sys.exit(f"report_state.json schema {state.get('schema')!r}; this importer knows schema 1")
    index = (a.bundle / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<div class="meta">(.*?)</div>', index, re.S)
    meta = [html.unescape(p).strip() for p in re.split(r"&nbsp;\|&nbsp;", m.group(1))] if m else []

    batch_size = state["batch_size"]
    # case_slots is empty in a report whose index was rebuilt; then the batch page is the one
    # that names the case, else the position in case_order
    batch_text = {f.name: f.read_text(encoding="utf-8", errors="replace")
                  for f in sorted(a.bundle.glob("batch_*.html"))}
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from json2hugo import is_excluded, read_excludes
    excluded = read_excludes(a.exclude)
    dropped = {n for n in state["case_order"] if is_excluded(state["case_models"].get(n, ""), excluded)}
    cases = {}
    for pos, name in enumerate(state["case_order"]):
        if name in dropped:
            continue
        slot = state["case_slots"].get(name)
        if slot is not None:
            batch = f"batch_{slot // batch_size + 1:03d}.html"
        else:
            batch = next((n for n, t in batch_text.items() if f'"{name}"' in t or f">{name}<" in t),
                         f"batch_{pos // batch_size + 1:03d}.html")
        cases[name] = {
            "name": name,
            "model": state["case_models"].get(name, ""),
            "updated": state["case_updated"].get(name, ""),
            "batch": batch,
            "checks": [],
        }
    leaks = []
    for row in state["rows"]:
        if row.get("case") in dropped:
            continue
        row = {k: v for k, v in row.items() if k not in DROP_FIELDS}
        for k, v in row.items():
            if isinstance(v, str) and LOCAL_PATH.search(v):
                leaks.append((row.get("case"), k, v))
        err_key, tol_key = MODE_FIELDS.get(row.get("check_mode"), (None, None))
        row["error"] = row.get(err_key) if err_key else None
        row["tol"] = row.get(tol_key) if tol_key else None
        row["tol_text"] = tol_text(row)
        case = cases[row["case"]]
        if row.get("solver") and "solver" not in case:
            case["solver"] = f'{row["solver"]}, rtol {row.get("solver_rtol")}'
        case["checks"].append(row)

    totals = {}
    for c in cases.values():
        verdicts = [r["verdict"] for r in c["checks"]]
        c["counts"] = {v: verdicts.count(v) for v in sorted(set(verdicts))}
        c["verdict"] = ("FAIL" if "FAIL" in verdicts else "PASS" if "PASS" in verdicts
                        else verdicts[0] if verdicts else "NONE")
        for v in verdicts:
            totals[v] = totals.get(v, 0) + 1

    out = {"meta": meta, "totals": totals, "cases": list(cases.values()),
           "ncases": len(cases), "nchecks": sum(totals.values())}
    (a.site / "data").mkdir(exist_ok=True)
    (a.site / "data" / "testreport.json").write_text(json.dumps(out, indent=1), encoding="utf-8")

    dst = a.site / "static" / "tests" / "modcheck"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in a.bundle.glob("*.html"):
        shutil.copy2(f, dst / f.name)
    # ModCheck's own pages list every case: drop the excluded ones from the batch pages
    for f in sorted(dst.glob("batch_*.html")) if dropped else []:
        t = f.read_text(encoding="utf-8")
        for name in dropped:
            t = re.sub(r'<div class="case-card[^"]*"><div class="case-head"><h2>%s</h2>.*?(?=<div class="case-card|</main>)'
                       % re.escape(name), "", t, flags=re.S)
            t = re.sub(r", %s\b|\b%s, " % (re.escape(name), re.escape(name)), "", t)
        f.write_text(t, encoding="utf-8")
    # and from the index: its table rows, the batch lists and the summary tiles
    if dropped and (dst / "index.html").is_file():
        t = (dst / "index.html").read_text(encoding="utf-8")
        for name in dropped:
            t = re.sub(r"<tr>(?:(?!</tr>).)*?\b%s\b(?:(?!</tr>).)*?</tr>" % re.escape(name), "", t, flags=re.S)
            t = re.sub(r", %s\b|\b%s, " % (re.escape(name), re.escape(name)), "", t)
        # and its summary tiles: the dropped cases and their checks out of the counts
        gone = [r.get("verdict") for r in state["rows"] if r.get("case") in dropped]
        less = {"cases": len(dropped), "checks": len(gone),
                "failed": gone.count("FAIL"), "missing": gone.count("MISSING")}
        less["passed"] = len(gone) - less["failed"] - less["missing"]
        t = re.sub(r'(<div class="n">)(\d+)(</div><div class="label">(\w+)</div>)',
                   lambda m: f"{m[1]}{int(m[2]) - less.get(m[4], 0)}{m[3]}", t)
        (dst / "index.html").write_text(t, encoding="utf-8")
    if (a.bundle / "data").is_dir():
        shutil.copytree(a.bundle / "data", dst / "data")
    for f in dst.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".csv") and LOCAL_PATH.search(f.read_text(encoding="utf-8", errors="replace")):
            leaks.append((None, str(f.relative_to(dst)), "local path in file"))

    print(f"{len(cases)} cases, {sum(totals.values())} checks: {totals}"
          + (f"; left off (exclude list): {', '.join(sorted(dropped))}" if dropped else ""))
    if leaks:
        for l in leaks[:20]:
            print("possible local path:", l, file=sys.stderr)
        sys.exit("refusing to publish a bundle with local paths; check the lines above")


if __name__ == "__main__":
    main()

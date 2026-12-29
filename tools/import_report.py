#!/usr/bin/env python3
"""Import ModCheck HTML report bundles into the Hugo site.

A bundle is ModCheck's HtmlReports folder: index.html, batch_NNN.html, data/ and
report_state.json. A release is tested by one case list per library (the library and,
for example, Tests), each with its own bundle; --bundle is given once per bundle, or once for a folder
holding them (an unzipped modcheck-report.zip of several libraries, tools/attach_report.py).
This script

  * writes data/testreport.json (schema 2): the totals over all bundles; per bundle its
    library, run metadata (from its index.html) and counts; one entry per case (library,
    model, source link, batch page, checks), from report_state.json; the Hugo templates and
    the content adapter content/tests/_content.gotmpl render the report from it;
  * copies each bundle's HTML pages and data/ to static/tests/modcheck/<library>/ (one bundle:
    to static/tests/modcheck/ itself), unchanged, for the plots ModCheck draws.

The documented library's bundle (params.libraryPackage) comes first. Case pages are
/tests/<case>, so two bundles may not share a case name. Local paths are dropped from the
data (the funnel_dir field). Only the Python standard library is used.

Usage: import_report.py --bundle <HtmlReports> [--bundle ...] --site <site root>
                        [--exclude exclude.txt] [--library-dir library --source-url URL]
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


CLASS_KEYWORD = r"(?:model|block|class|package|record|function|connector|type|operator)"


def top_packages(state):
    """The top packages of a bundle's models, e.g. ['IndustrialControlSystems', 'Tests']."""
    return sorted({m.split(".")[0] for m in state["case_models"].values() if m})


def find_bundles(paths):
    """Each --bundle is a ModCheck HtmlReports folder, or a folder whose subfolders are (an
    unzipped modcheck-report.zip of several libraries, as tools/attach_report.py writes it)."""
    found = []
    for p in paths:
        if (p / "report_state.json").is_file():
            found.append(p)
            continue
        subs = sorted(d for d in p.iterdir() if d.is_dir() and (d / "report_state.json").is_file()) if p.is_dir() else []
        if not subs:
            sys.exit(f"{p} is neither a ModCheck HtmlReports folder (report_state.json) nor a folder of them")
        found.extend(subs)
    return found


def library_package(site):
    """params.libraryPackage of hugo.yaml (the documented library; its bundle comes first)."""
    m = re.search(r"(?m)^\s*libraryPackage:\s*(\S+)", (site / "hugo.yaml").read_text(encoding="utf-8")) \
        if (site / "hugo.yaml").is_file() else None
    return m.group(1) if m else ""


def source_link(library_dir, model, base):
    """URL of the Modelica source of class `model` in the checked-out library: its own .mo file,
    else the line declaring it in the enclosing file (package.mo, or a file holding several
    classes). None when the class is not found."""
    if not (library_dir and base and model):
        return None
    parts, d, rest, f = model.split("."), Path(library_dir), [], None
    for i, part in enumerate(parts):
        if (d / part).is_dir():
            d = d / part
        elif (d / f"{part}.mo").is_file():
            f, rest = d / f"{part}.mo", parts[i + 1:]
            break
        else:
            f, rest = d / "package.mo", parts[i:]
            break
    else:
        f = d / "package.mo"
    if not f.is_file():
        return None
    url = f"{base.rstrip('/')}/{f.relative_to(library_dir).as_posix()}"
    if rest:
        decl = re.compile(r"^\s*(?:\w+\s+)*%s\s+%s\s*(?:\"|=|\(|$)" % (CLASS_KEYWORD, re.escape(rest[-1])))
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if decl.match(line):
                return f"{url}#L{n}"
        return None
    return url


def import_bundle(bundle, dst, prefix, label, excluded, library_dir, source_base):
    """Read one bundle into case entries, copy its pages to dst. prefix: the bundle's folder
    under static/tests/modcheck/ ('' for a single bundle), so the batch fields are site paths."""
    from json2hugo import is_excluded
    state = json.loads((bundle / "report_state.json").read_text(encoding="utf-8"))
    if state.get("schema") != 1:
        sys.exit(f"{bundle}: report_state.json schema {state.get('schema')!r}; this importer knows schema 1")
    index = (bundle / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<div class="meta">(.*?)</div>', index, re.S)
    meta = [html.unescape(re.sub(r"<[^>]+>", "", p)).strip() for p in re.split(r"&nbsp;\|&nbsp;", m.group(1))] if m else []

    batch_size = state["batch_size"]
    # case_slots is empty in a report whose index was rebuilt; then the batch page is the one
    # that names the case, else the position in case_order
    batch_text = {f.name: f.read_text(encoding="utf-8", errors="replace")
                  for f in sorted(bundle.glob("batch_*.html"))}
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
        model = state["case_models"].get(name, "")
        cases[name] = {
            "name": name,
            "library": label,
            "model": model,
            "source": source_link(library_dir, model, source_base),
            "updated": state["case_updated"].get(name, ""),
            "batch": f"{prefix}/{batch}" if prefix else batch,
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

    dst.mkdir(parents=True)
    for f in bundle.glob("*.html"):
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
    if (bundle / "data").is_dir():
        shutil.copytree(bundle / "data", dst / "data")
    for f in dst.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".csv") and LOCAL_PATH.search(f.read_text(encoding="utf-8", errors="replace")):
            leaks.append((None, str(f.relative_to(dst.parent if prefix else dst)), "local path in file"))
    entry = {"library": label, "dir": prefix,
             "index": f"/tests/modcheck/{prefix + '/' if prefix else ''}index.html",
             "meta": meta, "totals": totals, "ncases": len(cases), "nchecks": sum(totals.values())}
    return entry, cases, dropped, leaks


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, type=Path, action="append",
                    help="ModCheck HtmlReports folder, or a folder of them (one per library); repeatable")
    ap.add_argument("--exclude", type=Path, help="file of classes left off the site (exclude.txt)")
    ap.add_argument("--site", required=True, type=Path)
    ap.add_argument("--library-dir", type=Path, help="checked-out library release, for the source links")
    ap.add_argument("--source-url", help="URL of the library's files at the release, "
                                         "e.g. https://github.com/OWNER/REPO/blob/v2.0.3")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from json2hugo import read_excludes
    excluded = read_excludes(a.exclude)
    primary = library_package(a.site)

    bundles = []
    for b in find_bundles(a.bundle):
        state = json.loads((b / "report_state.json").read_text(encoding="utf-8"))
        pkgs = top_packages(state)
        pkgs = [p for p in pkgs if p == primary] + [p for p in pkgs if p != primary]
        bundles.append((b, ", ".join(pkgs) or b.name, pkgs[0] if len(pkgs) == 1 else b.name))
    bundles.sort(key=lambda x: (not x[1].startswith(primary) if primary else False, x[1]))
    if len(bundles) > 1:
        dirs = [d for _, _, d in bundles]
        if len(set(dirs)) != len(dirs):
            sys.exit(f"two bundles of one library: {', '.join(str(b) for b, _, _ in bundles)}")

    root = a.site / "static" / "tests" / "modcheck"
    if root.exists():
        shutil.rmtree(root)
    entries, cases, dropped, leaks, owner = [], {}, set(), [], {}
    for b, label, d in bundles:
        prefix = d if len(bundles) > 1 else ""
        entry, bcases, bdropped, bleaks = import_bundle(b, root / prefix if prefix else root, prefix, label,
                                                        excluded, a.library_dir, a.source_url)
        clash = sorted(set(bcases) & set(cases))
        if clash:
            sys.exit(f"case name(s) in both {owner[clash[0]]} and {label}: {', '.join(clash[:10])}. "
                     "The site's case pages are /tests/<case>; rename the cases in one case list.")
        owner.update({n: label for n in bcases})
        entries.append(entry); cases.update(bcases); dropped |= bdropped; leaks += bleaks

    totals = {}
    for e in entries:
        for k, v in e["totals"].items():
            totals[k] = totals.get(k, 0) + v
    out = {"schema": 2, "meta": entries[0]["meta"] if len(entries) == 1 else [],
           "bundles": entries, "totals": totals, "cases": list(cases.values()),
           "ncases": len(cases), "nchecks": sum(totals.values())}
    (a.site / "data").mkdir(exist_ok=True)
    (a.site / "data" / "testreport.json").write_text(json.dumps(out, indent=1), encoding="utf-8")

    print(f"{len(cases)} cases, {sum(totals.values())} checks: {totals}"
          + (f" from {len(entries)} bundles ({'; '.join(e['library'] for e in entries)})" if len(entries) > 1 else "")
          + (f"; left off (exclude list): {', '.join(sorted(dropped))}" if dropped else ""))
    if leaks:
        for l in leaks[:20]:
            print("possible local path:", l, file=sys.stderr)
        sys.exit("refusing to publish a bundle with local paths; check the lines above")


if __name__ == "__main__":
    main()

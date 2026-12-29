#!/usr/bin/env python3
"""Self-test of the report tools: attach_report.py and import_report.py on synthetic bundles.

Builds two small ModCheck HtmlReports bundles (libraries Lib and Tests) and a small library
checkout in a temporary folder, then checks:

  * two bundles: attach_report.py --dry-run zips one folder per library; import_report.py reads
    the unzipped folder, sums the totals, puts the documented library first, and writes site
    paths for the batch pages and the ModCheck index of each library;
  * one bundle: the zip and the site keep the layout of the reports up to v2.0.3;
  * refusals: a local path left in a bundle, a case name in two bundles, two bundles of one
    library;
  * the exclude list drops a case;
  * source links: a class's own file, a class declared inside package.mo (line anchor), a
    class that is not there, and documentation prose that only looks like a declaration.

Only the Python standard library is used. Exit status 0 when every check passes.

Usage: tools/selftest_report.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def run(*args):
    return subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True, text=True)


def bundle(root, lib, cases, meta, extra_index=""):
    """A ModCheck HtmlReports folder for `cases` [(name, model, verdicts)]."""
    root.mkdir(parents=True)
    rows = [{"case": n, "variable": f"y{i}", "check_mode": "funnel", "verdict": v,
             "max funnel error": 0.0, "tolerance": 1e-3, "funnel_dir": "/home/someone/x"}
            for n, _, vs in cases for i, v in enumerate(vs)]
    state = {"schema": 1, "batch_size": 2,
             "case_order": [n for n, _, _ in cases],
             "case_slots": {n: i for i, (n, _, _) in enumerate(cases)},
             "case_models": {n: m for n, m, _ in cases},
             "case_updated": {n: "2026-12-05 00:00 UTC" for n, _, _ in cases},
             "rows": rows}
    (root / "report_state.json").write_text(json.dumps(state), encoding="utf-8")
    (root / "index.html").write_text(
        f'<html><body><header><h1>{lib} regression report</h1><div class="meta">{meta}'
        f'&nbsp;|&nbsp; library: {lib} &nbsp;|&nbsp; full run</div></header>{extra_index}</body></html>',
        encoding="utf-8")
    for b in range((len(cases) + 1) // 2):
        names = [n for n, _, _ in cases[2 * b:2 * b + 2]]
        (root / f"batch_{b + 1:03d}.html").write_text(
            "<main>" + "".join(f'<div class="case-card"><div class="case-head"><h2>{n}</h2></div></div>'
                               for n in names) + "</main>", encoding="utf-8")
    (root / "data").mkdir()
    (root / "data" / "plot.csv").write_text("t,y\n0,1\n", encoding="utf-8")
    return root


def site(root, package="Lib"):
    root.mkdir(parents=True)
    (root / "hugo.yaml").write_text(f"params:\n  github: OWNER/REPO\n  libraryPackage: {package}\n", encoding="utf-8")
    return root


def library(root):
    """A library checkout: Lib/Controllers/PID.mo, a block declared inside Lib/Blocks/package.mo,
    Tests/T1.mo."""
    (root / "Lib" / "Controllers").mkdir(parents=True)
    (root / "Lib" / "Blocks").mkdir()
    (root / "Tests").mkdir()
    (root / "Lib" / "package.mo").write_text("package Lib\nend Lib;\n", encoding="utf-8")
    (root / "Lib" / "Controllers" / "package.mo").write_text("within Lib;\npackage Controllers\nend Controllers;\n")
    (root / "Lib" / "Controllers" / "PID.mo").write_text("within Lib.Controllers;\nmodel PID\nend PID;\n")
    (root / "Lib" / "Blocks" / "package.mo").write_text(
        'within Lib;\npackage Blocks\n  annotation(Documentation(info="<html>\n'
        '  block Gain is described below\n</html>"));\n'
        '  block Gain "A gain"\n  end Gain;\nend Blocks;\n')
    (root / "Tests" / "package.mo").write_text("package Tests\nend Tests;\n")
    (root / "Tests" / "T1.mo").write_text("within Tests;\nmodel T1\nend T1;\n")
    return root


def import_site(tmp, name, bundles, exclude=None):
    s = site(tmp / name)
    args = [TOOLS / "import_report.py", "--site", s, "--library-dir", tmp / "library",
            "--source-url", "https://github.com/OWNER/REPO/blob/v1"]
    for b in bundles:
        args += ["--bundle", b]
    if exclude:
        (tmp / f"{name}-exclude.txt").write_text(exclude + "\n")
        args += ["--exclude", tmp / f"{name}-exclude.txt"]
    r = run(*args)
    data = json.loads((s / "data" / "testreport.json").read_text()) if r.returncode == 0 else None
    return r, s, data


def dry_run(*bundle_args):
    r = run(TOOLS / "attach_report.py", "--tag", "v1", "--dry-run", *bundle_args)
    z = next((w for w in r.stdout.split() if w.endswith("modcheck-report.zip")), None)
    return r, (zipfile.ZipFile(z) if z else None)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="selftest-report-"))
    library(tmp / "library")
    lib = bundle(tmp / "b" / "Lib", "Lib", [("Controllers_PID", "Lib.Controllers.PID", ["PASS", "PASS"]),
                                             ("Blocks_Gain", "Lib.Blocks.Gain", ["PASS"])], "source: impact")
    tests = bundle(tmp / "b" / "Tests", "Tests", [("T1", "Tests.T1", ["PASS", "FAIL"]),
                                                   ("T2", "Tests.T2", ["PASS"]),
                                                   ("T3", "Tests.T3", ["MISSING"])], "source: impact")

    # two bundles, Tests given first: zip with one folder per library
    r, z = dry_run("--bundle", tests, "--bundle", lib)
    check(r.returncode == 0 and z is not None, f"attach: two bundles zip ({r.stderr.strip()[-200:]})")
    names = set(z.namelist()) if z else set()
    check({"Lib/report_state.json", "Tests/report_state.json", "Lib/index.html", "Tests/data/plot.csv"} <= names,
          "attach: one folder per library in the zip")
    check(not any(n.count("/") == 0 for n in names), "attach: nothing at the zip's root with two bundles")
    st = json.loads(z.read("Lib/report_state.json")) if z else {}
    check(all("funnel_dir" not in row for row in st.get("rows", [{}])), "attach: funnel_dir dropped")
    unz = tmp / "unzipped"
    z.extractall(unz)

    r, s, d = import_site(tmp, "site2", [unz])
    check(r.returncode == 0, f"import: unzipped two-library zip ({r.stderr.strip()[-200:]})")
    if d:
        check(d["schema"] == 2 and [b["library"] for b in d["bundles"]] == ["Lib", "Tests"],
              "import: two bundles, the documented library first")
        check(d["totals"] == {"PASS": 5, "FAIL": 1, "MISSING": 1} and d["ncases"] == 5 and d["nchecks"] == 7,
              "import: totals summed over the bundles")
        check([b["ncases"] for b in d["bundles"]] == [2, 3] and d["bundles"][1]["index"] == "/tests/modcheck/Tests/index.html",
              "import: per-bundle counts and ModCheck index")
        by = {c["name"]: c for c in d["cases"]}
        check(by["T3"]["batch"] == "Tests/batch_002.html" and by["T3"]["library"] == "Tests",
              "import: batch page as a site path with the library folder")
        check((s / "static/tests/modcheck/Tests/batch_002.html").is_file()
              and (s / "static/tests/modcheck/Lib/data/plot.csv").is_file(), "import: pages copied per library")
        check(by["Controllers_PID"]["source"] == "https://github.com/OWNER/REPO/blob/v1/Lib/Controllers/PID.mo",
              "source: a class's own file")
        check(by["Blocks_Gain"]["source"] == "https://github.com/OWNER/REPO/blob/v1/Lib/Blocks/package.mo#L6",
              f"source: a class in package.mo, anchored at its declaration, not the prose ({by['Blocks_Gain']['source']})")
        check(by["T2"]["source"] is None, "source: a class not in the checkout has none")

    # the same two bundles given as two --bundle
    r, _, d2 = import_site(tmp, "site2b", [lib, tests])
    check(r.returncode == 0 and d2 and d2["totals"] == d["totals"], "import: two --bundle as one folder of bundles")

    # one bundle: the layout of the reports up to v2.0.3
    r, z1 = dry_run("--bundle", lib)
    check(r.returncode == 0 and z1 and "report_state.json" in z1.namelist(), "attach: one bundle at the zip's root")
    r, s1, d1 = import_site(tmp, "site1", [lib])
    check(r.returncode == 0 and d1 and d1["bundles"][0]["index"] == "/tests/modcheck/index.html"
          and d1["cases"][0]["batch"] == "batch_001.html" and d1["meta"]
          and (s1 / "static/tests/modcheck/index.html").is_file(), "import: one bundle keeps today's paths")

    # exclude list
    r, _, dx = import_site(tmp, "sitex", [lib, tests], exclude="Tests.T2")
    check(r.returncode == 0 and dx and "T2" not in {c["name"] for c in dx["cases"]} and dx["ncases"] == 4,
          "import: an excluded class's case is dropped")

    # refusals
    leak = bundle(tmp / "b" / "Leak", "Leak", [("L1", "Leak.L1", ["PASS"])], "source: C:\\Users\\me\\lib")
    r, _ = dry_run("--bundle", lib, "--bundle", leak)
    check(r.returncode != 0 and "local path" in r.stderr, "attach: refuses a local path in one bundle")
    server = "/home/jovyan/impact/local_projects/project_0/"
    refused = f"<p>refused as expected: ...in file '{server}Srv/PID.mo': Assertion failed: N = -10</p>"
    srv = bundle(tmp / "b" / "Srv", "Srv", [("S1", "Srv.S1", ["PASS"])], "source: impact", refused)
    r, zs = dry_run("--bundle", srv)
    page = zs.read("index.html").decode() if zs else ""
    check(r.returncode == 0 and "in file 'Srv/PID.mo': Assertion failed: N = -10" in page and "/home/" not in page,
          f"attach: a class file on the Impact server is named from its library on ({r.stderr.strip()[-200:]})")
    other = bundle(tmp / "b" / "Other", "Other", [("O1", "Other.O1", ["PASS"])], "source: impact",
                   refused + "<p>/home/someone/impact/secret.txt</p>")
    r, _ = dry_run("--bundle", other)
    check(r.returncode != 0 and "1 local path" in r.stderr, "attach: refuses any other path next to it")
    dup = bundle(tmp / "b" / "Dup", "Dup", [("T1", "Dup.T1", ["PASS"])], "source: impact")
    r, _ = dry_run("--bundle", tests, "--bundle", dup)
    check(r.returncode != 0 and "T1" in r.stderr, "attach: refuses a case name in two bundles")
    r, _, _ = import_site(tmp, "sitedup", [tests, dup])
    check(r.returncode != 0 and "T1" in r.stderr, "import: refuses a case name in two bundles")
    r, _ = dry_run("--bundle", lib, "--bundle", lib)
    check(r.returncode != 0, "attach: refuses two bundles of one library")
    mixed = bundle(tmp / "b" / "Mixed", "Mixed", [("M1", "A.M1", ["PASS"]), ("M2", "B.M2", ["PASS"])], "x")
    r, _ = dry_run("--bundle", lib, "--bundle", mixed)
    check(r.returncode != 0 and "NAME=" in r.stderr, "attach: a bundle of several packages needs a name")
    r, zm = dry_run("--bundle", lib, "--bundle", f"Mixed={mixed}")
    check(r.returncode == 0 and zm and "Mixed/report_state.json" in zm.namelist(), "attach: --bundle NAME=DIR")

    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

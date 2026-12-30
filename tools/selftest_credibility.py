#!/usr/bin/env python3
# Copyright © 2026 Model Based Innovation LLC. All rights reserved.
"""Self-test of tools/import_credibility.py: claim tables with fold-outs, as reports from 2.0.6 on have them.

A small synthetic notebook; only the Python standard library. Exit status 0 when every check passes.

Usage: tools/selftest_credibility.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def test_credibility(tmp):
    """A claim table as the 2.0.6 report writes it: fold-outs with lists and links in its cells."""
    def cell(i, body=""):
        return (f'<div><a href="https://github.com/O/R/blob/v1/Lib/A.mo#L{i}">claim-{i}</a></div>'
                f'<details><summary>1 test(s), 1 check(s)</summary><ul><li><a href="/tests/T{i}">T{i}</a>'
                f'<ul><li>check: passed, error / toler&shy;ance 0.1</li></ul></li></ul>{body}</details>')

    def table(n, body=""):
        return ('<table class="dataframe rd-tbl"><caption>claims &lt;tr&gt;</caption><thead><tr><th>claim</th></tr></thead>'
                "<tbody>" + "".join(f"<tr><td>{cell(i, body)}</td></tr>" for i in range(n)) + "</tbody></table>")

    inner = "<table><tr><td>a</td></tr><tr><td>b</td></tr></table>"
    tables = [table(3), table(40, inner), table(70)]
    nb = {"cells": [{"cell_type": "markdown", "source": "# Part\n## 3 Claims\ntext"}] + [
        {"cell_type": "code", "source": "show()", "execution_count": i + 1,
         "outputs": [{"output_type": "display_data", "data": {"text/html": t}}]} for i, t in enumerate(tables)]}
    folder = tmp / "credlib" / "Resources" / "Notebooks"
    folder.mkdir(parents=True)
    (folder / "Lib_Credibility_Part1.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    (tmp / "credsite").mkdir()
    r = subprocess.run([sys.executable, "-I", str(TOOLS / "import_credibility.py"), "--library", str(tmp / "credlib"),
                        "--site", str(tmp / "credsite")], capture_output=True, text=True)
    check(r.returncode == 0, f"credibility: import of a report with fold-outs {r.stderr[-300:]}")
    blocks = [b for b in json.loads((tmp / "credsite/data/credibility.json").read_text(encoding="utf-8"))["blocks"]
              if b["kind"] == "html"]
    check([b["html"] for b in blocks] == tables, "credibility: details and links pass through unchanged")
    check([b["rows"] for b in blocks] == [4, 41, 71],
          f"credibility: only the table's own rows count, not those in a fold-out ({[b['rows'] for b in blocks]})")
    limit = int(re.search(r"default 0 \.rows\)\) (\d+)", (TOOLS.parent / "layouts/credibility/single.html").read_text()).group(1))
    check([b["rows"] > limit for b in blocks] == [False, False, True], "credibility: only the long table is folded")


def main():
    with tempfile.TemporaryDirectory(prefix="selftest-credibility-") as d:
        test_credibility(Path(d))
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Import the library's credibility report into the Hugo site.

The report is the set of executed notebooks the library release carries in
Resources/Notebooks/<Library>_Credibility_Part<N>.ipynb (Credible Modeling Process, written with
the credible-process report kit). This script joins the parts and writes data/credibility.json,
which layouts/credibility/single.html renders at /credibility/: headings (with anchors for the
table of contents), the Markdown text, and the HTML each cell displayed, unchanged.

Left out: the code, the plain-text outputs, the title and banner of each part (the page has its
own), and the cells that only connect to the simulation server. A release without the notebooks gets no
report (exit 0, no data file). The import is refused if a notebook has an error output, a section
cell that was not run, or a local path in what would be published. Only the Python standard
library is used.

Usage: import_credibility.py --library <library checkout> --site <site root>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
STYLE = re.compile(r"<style>(.*?)</style>", re.S)
KPI = re.compile(r'<div class="k">(.*?)</div><div class="v">(.*?)</div>', re.S)
LOCAL = re.compile(r"/home/\w|/mnt/[a-z]/|[A-Z]:\\\\?Users|file://")
SKIP_CALL = re.compile(r"^\s*\w+\.connect\(\)\s*$")   # shows the server's workspace, no evidence


# __CMP_Claim, __CMP_*: annotation names, which Markdown would read as emphasis
ANNOTATION = re.compile(r"(?<!`)__CMP_(?:\w+|\*)(?!`)")


def text(v):
    return v if isinstance(v, str) else "".join(v)


def prose(lines):
    return ANNOTATION.sub(lambda m: f"`{m.group(0)}`", "\n".join(lines))


class RowCounter(HTMLParser):
    """Counts the rows of a block's tables, not those of a table inside a cell (a fold-out)."""

    def __init__(self):
        super().__init__()
        self.depth = self.rows = 0

    def handle_starttag(self, tag, attrs):
        self.depth += tag == "table"
        self.rows += tag == "tr" and self.depth == 1

    def handle_endtag(self, tag):
        self.depth -= tag == "table"


def count_rows(html):
    counter = RowCounter()
    counter.feed(html)
    counter.close()
    return counter.rows


def notebooks(library: Path):
    found = library.glob("Resources/Notebooks/*_Credibility_Part*.ipynb")
    return sorted(found, key=lambda p: int(re.search(r"_Part(\d+)$", p.stem).group(1)))


def slug(title: str, used: set) -> str:
    m = re.match(r"(\d+(?:\.\d+)*)\b", title)
    base = "sec-" + m.group(1).replace(".", "-") if m else \
        re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    s, n = base, 2
    while s in used:
        s, n = f"{base}-{n}", n + 1
    used.add(s)
    return s


def convert(paths):
    blocks, css, summary, used = [], "", [], set()
    for path in paths:
        for cell in json.loads(path.read_text(encoding="utf-8"))["cells"]:
            src = text(cell["source"])
            if cell["cell_type"] == "markdown":
                buf = []
                fenced = False
                for line in src.splitlines():
                    fenced ^= line.lstrip().startswith("```")
                    m = None if fenced else HEADING.match(line)
                    if not m:
                        buf.append(line)
                        continue
                    if "\n".join(buf).strip():
                        blocks.append({"kind": "markdown", "text": prose(buf)})
                    buf = []
                    if len(m.group(1)) > 1:      # level 1 is the title of the part
                        blocks.append({"kind": "heading", "level": len(m.group(1)),
                                       "text": m.group(2), "id": slug(m.group(2), used)})
                if "\n".join(buf).strip():
                    blocks.append({"kind": "markdown", "text": prose(buf)})
                continue
            if cell["cell_type"] != "code" or not src.strip():
                continue
            if cell.get("execution_count") is None:
                raise SystemExit(f"{path.name}: a cell was not run: {src.splitlines()[0]}")
            if any(o["output_type"] == "error" for o in cell["outputs"]):
                raise SystemExit(f"{path.name}: a cell ended in an error: {src.splitlines()[0]}")
            if SKIP_CALL.match(src):
                continue
            for out in cell["outputs"]:
                data = out.get("data", {})
                if "text/html" not in data and "image/png" in data:
                    png = text(data["image/png"]).replace("\n", "")
                    blocks.append({"kind": "html", "html":
                                   f'<img class="rd-figure" alt="" src="data:image/png;base64,{png}">'})
                html = text(data.get("text/html", ""))
                if not html.strip():
                    continue
                if 'class="rd-hero"' in html:    # the kit's style sheet and banner
                    css = css or "\n".join(STYLE.findall(html))
                    continue
                if "Credibility report, part " in html and 'class="rd-note"' in html:
                    continue                     # "part n of N": the parts are one page here
                if ">checks satisfied<" in html:
                    summary = [{"name": k, "value": v} for k, v in KPI.findall(html)]
                blocks.append({"kind": "html", "html": html, "rows": count_rows(html)})
    return {"css": css, "summary": summary, "blocks": blocks}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--library", type=Path, required=True)
    ap.add_argument("--site", type=Path, required=True)
    a = ap.parse_args()
    target = a.site / "data" / "credibility.json"
    target.unlink(missing_ok=True)
    paths = notebooks(a.library)
    if not paths:
        print("credibility report: none in this library release")
        return
    report = convert(paths)
    body = json.dumps(report, ensure_ascii=False)
    # data URIs are base64: a match in them is no path
    hit = LOCAL.search(re.sub(r"base64,[A-Za-z0-9+/=]+", "", body))
    if hit:
        raise SystemExit(f"credibility report: local path in the published text: "
                         f"...{hit.string[max(0, hit.start() - 60):hit.end() + 60]}...")
    target.parent.mkdir(exist_ok=True)
    target.write_text(body, encoding="utf-8")
    print(f"credibility report: {len(paths)} parts, {len(report['blocks'])} blocks, "
          + ", ".join(f"{s['name']} {s['value']}" for s in report["summary"]))


if __name__ == "__main__":
    sys.exit(main())

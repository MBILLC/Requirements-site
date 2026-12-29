#!/usr/bin/env python3
"""Publish the ModCheck HTML report bundles of a library release, as the site expects them.

The site's test report of library release <tag> is the asset modcheck-report.zip of the release
report-<tag> of this site repository. The library's own releases may be
immutable once published, so a report made after the release cannot be attached to them; the
site falls back to a modcheck-report.zip on the library release itself if one was attached
before publishing. Its default engine is Modelon Impact. A release is tested by one case list per
library, on the release's tag; each writes its own bundle. The library's test workflows do that, and
tools/release_watch.py then calls this script. By hand, with bundles made by ModCheck:

  tools/attach_report.py --tag v2.1.0 --bundle <HtmlReports> [--bundle <HtmlReports of Tests>]  # check, zip, upload
  (the same with --dry-run)                                                       # check and zip only

Each bundle is named by its library: the top package of its models, or NAME in
--bundle NAME=PATH (needed when one bundle covers several top packages). With several bundles
the zip holds one folder per library; with one, the bundle's files are at the zip's root (the
layout of a report from one case list). tools/import_report.py reads both. Case names must be
unique across the bundles (the site's case pages are /tests/<case>).

The asset is public. The script works on a copy of the bundles: it drops the fields that hold
local paths (funnel_dir, as tools/import_report.py does) from report_state.json and the data
files, and shortens the path of a class file on a Modelon Impact server, which the message of a
refused model quotes, to the part from the library's folder on. It then refuses to go on if any
file still contains a local path (C:\\..., /home/..., /Users/..., \\\\server\\...).
Publishing needs the GitHub CLI (gh) with write access to the site repository. It creates the
release report-<tag> with the zip in one step (immutable releases accept assets only while being
created); if report-<tag> already exists the script stops: delete that release first to replace the
report. The names of both repositories are in tools/library.json; this file is the same in all
library sites.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script's folder out
from import_report import DROP_FIELDS, LOCAL_PATH  # noqa: E402

TEXT = {".html", ".json", ".csv", ".txt", ".js", ".md"}
# where a Modelon Impact server keeps an imported library: /home/<user>/impact/local_projects/<project>/<library>/...
SERVER_DIR = re.compile(r"/home/[\w.-]+/impact/local_projects/[\w.-]+/")


def strip(obj):
    if isinstance(obj, dict):
        return {k: strip(v) for k, v in obj.items() if k not in DROP_FIELDS}
    if isinstance(obj, list):
        return [strip(v) for v in obj]
    return obj


def bundle_arg(text):
    name, sep, path = text.partition("=")
    return (name, Path(path)) if sep and name and "/" not in name and "\\" not in name else ("", Path(text))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, type=bundle_arg, action="append", metavar="[NAME=]DIR",
                    help="ModCheck HtmlReports folder, one per library; repeatable")
    ap.add_argument("--tag", required=True, help="library release tag, e.g. v2.0.1")
    cfg = json.loads((Path(__file__).resolve().parent / "library.json").read_text(encoding="utf-8"))
    ap.add_argument("--repo", default=cfg["site"], help="repository of the report-<tag> release")
    ap.add_argument("--library", default=cfg["library"], help="library repository (for the notes)")
    ap.add_argument("--dry-run", action="store_true", help="check and zip, do not upload")
    a = ap.parse_args()

    bundles, owner = [], {}
    for name, path in a.bundle:
        if not (path / "report_state.json").is_file() or not (path / "index.html").is_file():
            sys.exit(f"{path} is not a ModCheck HtmlReports folder (index.html, report_state.json)")
        state = json.loads((path / "report_state.json").read_text(encoding="utf-8"))
        pkgs = sorted({m.split(".")[0] for m in state["case_models"].values() if m})
        if not name and len(a.bundle) > 1:
            if len(pkgs) != 1:
                sys.exit(f"{path} covers {', '.join(pkgs) or 'no package'}: name it, --bundle NAME={path}")
            name = pkgs[0]
        if name in [b[0] for b in bundles]:
            sys.exit(f"two bundles named {name}")
        for case in state["case_order"]:
            if case in owner:
                sys.exit(f"case {case} is in both {owner[case]} and {name or path}; "
                         "the site's case pages are /tests/<case>")
            owner[case] = name or str(path)
        verdicts = [r.get("verdict") for r in state["rows"]]
        bundles.append((name, path, len(state["case_order"]), len(verdicts), verdicts.count("PASS"),
                        ", ".join(pkgs)))

    tmp = Path(tempfile.mkdtemp(prefix="modcheck-report-"))
    work = tmp / "HtmlReports"
    for name, path, *_ in bundles:
        shutil.copytree(path, work / name if len(bundles) > 1 else work)
    cleaned = 0
    for f in work.rglob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        new = strip(data)
        if new != data:
            f.write_text(json.dumps(new, indent=1), encoding="utf-8")
            cleaned += 1

    shortened = 0
    for f in work.rglob("*"):
        if f.is_file() and f.suffix.lower() in TEXT:
            data = f.read_bytes()
            text = data.decode("utf-8", errors="surrogateescape")
            new, n = SERVER_DIR.subn("", text)
            if n:
                f.write_bytes(new.encode("utf-8", errors="surrogateescape"))
                shortened += n

    hits = []
    for f in sorted(work.rglob("*")):
        if f.is_file() and f.suffix.lower() in TEXT:
            for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                m = LOCAL_PATH.search(line)
                if m:
                    hits.append(f"{f.relative_to(work)}:{n}: ...{line[max(0, m.start() - 40):m.end() + 40]}...")
    if hits:
        print(f"{len(hits)} local path(s) left after cleaning; not attached:", file=sys.stderr)
        for h in hits[:30]:
            print("  " + h, file=sys.stderr)
        sys.exit(1)

    zpath = tmp / "modcheck-report.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(work.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(work).as_posix())
    files = sum(1 for _ in work.rglob("*") if _.is_file())
    for name, path, ncases, nchecks, npass, pkgs in bundles:
        print(f"{name or pkgs}: {ncases} cases, {nchecks} checks, {npass} PASS  ({path})")
    print(f"{files} files, {cleaned} JSON file(s) cleaned of local paths, {shortened} server path(s) shortened, "
          f"{zpath.stat().st_size / 1e6:.1f} MB: {zpath}")
    if a.dry_run:
        return
    rel = f"report-{a.tag}"
    if subprocess.run(["gh", "release", "view", rel, "--repo", a.repo],
                      capture_output=True).returncode == 0:
        sys.exit(f"{a.repo} already has release {rel}; delete it first to replace the report")
    counts = "\n".join(f"* {name or pkgs}: {ncases} cases, {nchecks} checks, {npass} PASS"
                       for name, _, ncases, nchecks, npass, pkgs in bundles)
    notes = (f"ModCheck test report of [{a.library} {a.tag}](https://github.com/{a.library}/releases/tag/{a.tag}), "
             f"shown on the library website. Not a release of the site.\n\n{counts}")
    subprocess.run(["gh", "release", "create", rel, str(zpath), "--repo", a.repo, "--title",
                    f"Test report for {a.tag}", "--notes", notes, "--latest=false"], check=True)
    print(f"published as {a.repo} release {rel}")


if __name__ == "__main__":
    main()

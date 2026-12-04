#!/usr/bin/env python3
"""Publish a ModCheck HTML report bundle for a library release, as the site expects it.

The site's test report of library release <tag> is the asset modcheck-report.zip of the release
report-<tag> of this site repository (MBILLC/Requirements-site). The library's own releases are
immutable once published, so a report made after the release cannot be attached to them; the
site falls back to a modcheck-report.zip on the library release itself if one was attached
before publishing. Its default engine is Modelon Impact: run the library's Impact case list
(Requirements/Resources/ModCheck/Impact/regression_cases_requirements_impact.yaml) with ModCheck
on a machine logged in to Impact, on the release's tag, then

  tools/attach_report.py --bundle <HtmlReports> --tag v0.23.0            # check, zip, upload
  tools/attach_report.py --bundle <HtmlReports> --tag v0.23.0 --dry-run  # check and zip only

The asset is public. The script works on a copy of the bundle: it drops the fields that hold
local paths (funnel_dir, as tools/import_report.py does) from report_state.json and the data
files, then refuses to go on if any file still contains a local path (C:\\..., /home/...,
/Users/..., \\\\server\\...). Publishing needs the GitHub CLI (gh) with write access to the
site repository. It creates the release report-<tag> with the zip in one step (immutable
releases accept assets only while being created); if report-<tag> already exists the script
stops: delete that release first to replace the report.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script's folder out
from import_report import DROP_FIELDS, LOCAL_PATH  # noqa: E402

TEXT = {".html", ".json", ".csv", ".txt", ".js", ".md"}


def strip(obj):
    if isinstance(obj, dict):
        return {k: strip(v) for k, v in obj.items() if k not in DROP_FIELDS}
    if isinstance(obj, list):
        return [strip(v) for v in obj]
    return obj


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, type=Path, help="ModCheck HtmlReports folder")
    ap.add_argument("--tag", required=True, help="library release tag, e.g. v0.23.0")
    ap.add_argument("--repo", default="MBILLC/Requirements-site", help="repository of the report-<tag> release")
    ap.add_argument("--library", default="MBILLC/Requirements", help="library repository (for the notes)")
    ap.add_argument("--dry-run", action="store_true", help="check and zip, do not upload")
    a = ap.parse_args()
    if not (a.bundle / "report_state.json").is_file() or not (a.bundle / "index.html").is_file():
        sys.exit(f"{a.bundle} is not a ModCheck HtmlReports folder (index.html, report_state.json)")

    tmp = Path(tempfile.mkdtemp(prefix="modcheck-report-"))
    work = tmp / "HtmlReports"
    shutil.copytree(a.bundle, work)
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
    print(f"{files} files, {cleaned} JSON file(s) cleaned of local paths, "
          f"{zpath.stat().st_size / 1e6:.1f} MB: {zpath}")
    if a.dry_run:
        return
    rel = f"report-{a.tag}"
    if subprocess.run(["gh", "release", "view", rel, "--repo", a.repo],
                      capture_output=True).returncode == 0:
        sys.exit(f"{a.repo} already has release {rel}; delete it first to replace the report")
    notes = (f"ModCheck test report of [{a.library} {a.tag}](https://github.com/{a.library}/releases/tag/{a.tag}), "
             "shown on the library website. Not a release of the site.")
    subprocess.run(["gh", "release", "create", rel, str(zpath), "--repo", a.repo, "--title",
                    f"Test report for {a.tag}", "--notes", notes, "--latest=false"], check=True)
    print(f"published as {a.repo} release {rel}")


if __name__ == "__main__":
    main()

# Requirements-site

Website of the [Requirements](https://github.com/MBILLC/Requirements) Modelica library:
its documentation and its ModCheck test report, for one library release. Built with Hugo in
the MBI branding of [modelbased.cloud](https://www.modelbased.cloud).

Status: work in progress, not published yet.

## Layout

| path | what |
|---|---|
| `hugo.yaml` | site configuration and menu |
| `themes/ma-hugo-theme/` | the MBI variant of ma-hugo-theme, copied from `MBILLC/www.modelbased.cloud` (`themes/ma-hugo-theme`); Bootstrap 5.3.3 and Font Awesome 6.5.2 are submodules at the versions the main site uses |
| `layouts/` | site templates: home page, documentation pages, test report |
| `content/tests/_content.gotmpl` | Hugo content adapter: one page per ModCheck case |
| `tools/build.sh` | the build, used locally and in CI |
| `tools/import_report.py` | imports a ModCheck `HtmlReports` bundle |
| `.github/workflows/site.yml` | builds on push and pull request; deploys on a manual run with `deploy`, a library-release dispatch, or a new library release (daily check, with `AUTO_DEPLOY`) |

Generated at build time and not committed: `library/` (the library at the release tag),
`content/docs/`, `static/docs-resources/`, `static/tests/modcheck/`, `data/*.json`.

## Building locally

```sh
git clone --recurse-submodules https://github.com/MBILLC/Requirements-site.git
cd Requirements-site
tools/build.sh --ref v0.21.0 --library-src ~/GitHub/Requirements \
               --bundle ~/GitHub/Requirements/Requirements/Resources/ModCheck/HtmlReports
hugo server       # preview at http://localhost:1313
```

Needs Hugo extended (≥ 0.126, for content adapters), git and Python 3.

## Inputs

* **Library release.** `build.sh` clones the library at `--ref`. The home page takes the
  version and description from the top package's description string; the license page shows
  the release's `LICENSE` unchanged.
* **Documentation.** Generated from the library's Modelica sources with
  [modelica-json](https://github.com/lbl-srg/modelica-json) (`tools/extract_docs.sh`, a
  pinned commit, Node 20, MSL 4.1.0) and turned into Hugo pages by `tools/json2hugo.py`.
  The class icons are drawn from the same JSON by `tools/icons.py` (base-class graphics,
  connector icons at their placements, `%name`/`%parameter` text); the MSL classes they build
  on are run through modelica-json as well. `tools/icons.py --json DIR --render CLASS` prints one
  icon as SVG.
* **Test report.** A ModCheck `HtmlReports` folder (`index.html`, `batch_NNN.html`,
  `data/`, `report_state.json` with schema 1). In CI it is the asset
  `modcheck-report.zip` of this repository's release `report-<tag>` (the library's releases are
  immutable, so a report made after a release cannot be attached to it), else of the library
  release itself; without it the site is built without a report.
  `import_report.py` refuses a bundle that contains local paths. The default engine is Modelon
  Impact: run the library's Impact case list with ModCheck by hand on the release's tag (the
  Impact server needs an interactive login, so CI cannot), then publish the `HtmlReports` folder
  with `tools/attach_report.py --bundle <HtmlReports> --tag <tag>`, which removes local paths
  from the public zip first (`--dry-run` checks and zips only).

* **Exclusions.** `exclude.txt` lists classes left off the site although the documented release
  still has them: no documentation page, and their cases are dropped from the test report (from
  ModCheck's own pages too, with the counts). This avoids a new report run when a class is removed
  in the library ahead of its next release. Remove an entry once no documented release has the class.

## Publishing

The site is served by GitHub Pages at <https://requirements.modelbased.cloud> (Pages source
"GitHub Actions"; the `github-pages` environment deploys from `main` only). DNS: a `CNAME`
record `requirements` → `mbillc.github.io` in the `modelbased.cloud` zone; the domain is
verified for the MBILLC organization. Each deployment writes `/version.txt` with the library
release it shows.

A deployment happens only

* by hand: *Actions → site → Run workflow* on `main` with **deploy** ticked (and optionally a
  library tag or branch as **ref**; empty means the latest release);
* on a `repository_dispatch` of type `library-release` (`client_payload.ref` = the tag), which
  needs a token with access to this repository in the sending repository; or
* by the daily check (05:17 UTC), when the library's latest release differs from
  `/version.txt` and the repository variable `AUTO_DEPLOY` is `true`. Without the variable the
  check only reports a notice.

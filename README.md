# Requirements-site

Website of the [Requirements](https://github.com/MBILLC/Requirements) Modelica library:
its documentation, its ModCheck test report and its credibility report, for one library release. Built with Hugo in
the MBI branding of [modelbased.cloud](https://www.modelbased.cloud).

Status: published at <https://requirements.modelbased.cloud>.

## Layout

| path | what |
|---|---|
| `hugo.yaml` | site configuration and menu |
| `themes/ma-hugo-theme/` | the MBI variant of ma-hugo-theme, copied from `MBILLC/www.modelbased.cloud` (`themes/ma-hugo-theme`); Bootstrap 5.3.3 and Font Awesome 6.5.2 are submodules at the versions the main site uses |
| `layouts/` | site templates: home page, documentation pages, test report |
| `content/tests/_content.gotmpl` | Hugo content adapter: one page per ModCheck case |
| `tools/build.sh` | the build, used locally and in CI |
| `tools/import_credibility.py` | imports the release's credibility report (executed notebooks) for `/credibility/` |
| `tools/import_report.py` | imports the ModCheck `HtmlReports` bundles, one per library |
| `tools/attach_report.py` | publishes a release's bundles as `modcheck-report.zip` of the release `report-<tag>` |
| `tools/release_watch.py` | decides whether a library release goes online, and publishes its test report from the library's test runs |
| `tools/library.json` | the library, the site, and the test workflows and case lists that a release needs |
| `tools/selftest_*.py` | test the scripts above on synthetic data (run in CI) |
| `.github/workflows/release-check.yml` | runs `site.yml` every hour to look for a new library release |
| `.github/workflows/site.yml` | builds on push and pull request; deploys a new library release by itself once its test report is there, and on a manual run with `deploy` |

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
* **Test report.** One ModCheck `HtmlReports` folder per case list that the release is tested with
  (`index.html`, `batch_NNN.html`, `data/`, `report_state.json` with schema 1). In CI they are the
  asset `modcheck-report.zip` of this repository's release `report-<tag>` (the library's releases
  are immutable, so a report made after a release cannot be attached to it), else of the library
  release itself; a build by hand without it has no report. With one case list the zip holds the
  bundle's files at its root; with several, as here since v0.25.0, one folder per library, and the test
  page then shows a table for each. Case names must be unique across the lists (the case pages are `/tests/<case>`).
  `import_report.py` refuses a bundle that contains local paths.

  The report is made by the library's workflow `regression.yml`, which runs the case lists
  `Requirements/Resources/ModCheck/Impact/regression_cases_requirements_impact.yaml` (the examples) and
  `Testing/Resources/ModCheck/Impact/regression_cases_testing_impact.yaml` (the tests) with ModCheck on
  a Modelon Impact server, with an API key. This site takes the report from the run's artifact (see
  *Publishing*). The artifact is kept for 10 days. By hand, for a run made elsewhere or an expired
  artifact: run both case lists with ModCheck on the release's tag, then publish the two `HtmlReports`
  folders with `tools/attach_report.py --bundle <HtmlReports> --bundle <HtmlReports> --tag <tag>`, which removes local
  paths from the public zip first (`--dry-run` checks and zips only).

* **Credibility report.** The executed notebooks
  `Resources/Notebooks/*_Credibility_Part<N>.ipynb` of the library checkout, joined into one page by
  `import_credibility.py`: text and displayed results, without the code. It refuses notebooks with
  errors, unexecuted cells or local paths. Releases have the notebooks since v0.24.0; the build of a
  later release without them fails, and the site stays as it is.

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

### After a library release

The site follows a library release by itself:

1. Publishing the release starts the library's `regression.yml` on the tag (2 to 4 hours).
2. This repository's workflow looks every hour for a library release newer than `/version.txt`.
   The library can also ask at once, with a `repository_dispatch` of type `library-release`
   (`client_payload.ref` = the tag), which needs a token with access to this repository there.
3. If there is no release `report-<tag>` here yet, the workflow takes the report from a
   successful regression run on the tag and the tag's commit, checks that every enabled case of
   the case lists is in it, and publishes it as `report-<tag>`.
4. It builds the site and deploys it.

Until there is a complete report, the site stays as it is: a release without a test report does not
replace a site that has one. The check says why in a notice and looks again an hour later. A
failed regression run therefore holds the release back until a run on the tag succeeds
(*Actions → regression → Run workflow* in the library, with the tag as the branch) or
a report is published by hand. Pre-releases are not deployed, and an older release does not
replace a newer one.

`EVENT=schedule python3 -I tools/release_watch.py plan` shows what the check would do now, and
changes nothing.

**A further test workflow or case list** is one more entry in `tools/library.json`: under `workflows`
its file, the name of its artifact, and each report folder in the artifact with the case list it must
cover. From then on a release waits for all of them, so add it when the release that brings the
workflow is due. Each list needs its own top package. For example, for a workflow `testing.yml` that
runs `Testing/Resources/regression_cases.yaml` and uploads `reports/testing/`:

```json
{
  "file": "testing.yml",
  "artifact": "testing-report-{run_number}",
  "reports": { "reports/testing": "Testing/Resources/regression_cases.yaml" }
}
```

The workflow must also run on the tag when a release is published, with its full case list, and it
should send the dispatch after success.

**Shared with the other library site.** `site.yml`, `release-check.yml`, `release_watch.py`,
`attach_report.py`, `import_report.py`, `selftest_release.py` and `selftest_report.py` are the same
files in [IndustrialControlSystems-site](https://github.com/MBILLC/IndustrialControlSystems-site), so a fix can be copied. What
differs is in `tools/library.json`.

**To hold it**, set the repository variable `AUTO_DEPLOY` to `false`: then neither the check nor the
dispatch publishes or deploys anything. Delete the variable to go on. It is not needed otherwise.

**The hourly check can stop.** GitHub disables scheduled workflows in a public repository after 60
days without activity in it. Then enable the workflow again under *Actions → release-check*. The
schedule has a workflow file of its own, so that `site.yml` stays enabled: the dispatch does not
depend on the schedule and is the safe way. Keep the library's token for it valid.

### By hand

*Actions → site → Run workflow* on `main` with **deploy** ticked, and optionally a library tag or
branch as **ref** (empty means the latest release). This deploys at once, also when `AUTO_DEPLOY` is
`false` and also without a test report. After a branch was deployed by hand, the
hourly check replaces it with the latest release as soon as that has a report.

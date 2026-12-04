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
| `.github/workflows/site.yml` | builds on push and pull request; deploys on manual run or library-release dispatch |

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
  [modelica-json](https://github.com/lbl-srg/modelica-json). Not wired in yet:
  `build.sh` calls `tools/extract_docs.sh` once it exists.
* **Test report.** A ModCheck `HtmlReports` folder (`index.html`, `batch_NNN.html`,
  `data/`, `report_state.json` with schema 1). In CI it is the release asset
  `modcheck-report.zip` of the library release; without it the site is built without a report.
  `import_report.py` refuses a bundle that contains local paths.

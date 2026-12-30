#!/usr/bin/env bash
# Build the Requirements library site.
#
#   tools/build.sh [--ref TAG] [--library-src URL|PATH] [--bundle DIR]... [-- hugo args...]
#
#   --ref          library tag to document (default: the latest release of MBILLC/Requirements)
#   --library-src  where to clone the library from (default: https://github.com/MBILLC/Requirements.git;
#                  a local checkout works too, its committed state at --ref is used)
#   --bundle       ModCheck HtmlReports folder for the test report, or a folder of them (one per
#                  library); repeatable, one per case list (default: none)
#
# Steps: check out the library at --ref into library/, generate the documentation pages,
# import the report bundle and the release's credibility report, run Hugo. Everything generated is git-ignored.
set -euo pipefail
cd "$(dirname "$0")/.."

REF="" ; SRC="https://github.com/MBILLC/Requirements.git" ; BUNDLES=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref) REF="$2"; shift 2 ;;
    --library-src) SRC="$2"; shift 2 ;;
    --bundle) BUNDLES+=(--bundle "$2"); shift 2 ;;
    --) shift; break ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$REF" ]]; then
  REF=$(git ls-remote --tags --refs "$SRC" 'v*' | sed 's|.*refs/tags/||' | sort -V | tail -1)
fi
echo "library: $SRC at $REF"

rm -rf library
git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$REF" "$SRC" library

# Documentation pages: generated with modelica-json (tools/extract_docs.sh).
if [[ -x tools/extract_docs.sh ]]; then
  tools/extract_docs.sh library "$REF"
else
  echo "documentation extraction not configured: building without documentation pages"
fi

rm -f data/testreport.json; rm -rf static/tests/modcheck
if [[ ${#BUNDLES[@]} -gt 0 ]]; then
  # source links of models without a documentation page: the public repository named in hugo.yaml
  # (params.github), at the release
  GITHUB=$(sed -n 's/^ *github: *\([^ #]*\).*/\1/p' hugo.yaml | head -1)
  python3 -I tools/import_report.py "${BUNDLES[@]}" --site . --exclude exclude.txt \
    --library-dir library ${GITHUB:+--source-url "https://github.com/$GITHUB/blob/$REF"}
fi

# Credibility report: the executed notebooks of the release (Resources/Notebooks). Releases have them
# since v0.24.0: a later one without them must not take the report off the site unnoticed.
python3 -I tools/import_credibility.py --library library --site .
if [[ ! -f data/credibility.json && "$(printf '%s\n' v0.24.0 "$REF" | sort -V | head -1)" == v0.24.0 ]]; then
  echo "error: $REF has no credibility report (Resources/Notebooks/*_Credibility_Part*.ipynb)" >&2
  exit 1
fi

hugo --gc --minify "$@"

# The site is public: no links into private repositories (ModCheck, credible-process-tools).
if grep -rIlE -i "github\.com/MBILLC/(ModCheck|credible-process-tools)" public/ ; then
  echo "error: the built site links a private repository (files above)" >&2
  exit 1
fi

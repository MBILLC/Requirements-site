#!/usr/bin/env bash
# Generate the documentation pages from the library's Modelica sources with modelica-json.
#
#   tools/extract_docs.sh LIBRARY_CHECKOUT REF
#
# Needs node >= 20, npm and git. modelica-json and the Modelica Standard Library are fetched
# into .cache/ at pinned versions on first use. The JSON goes to .cache/docs-json/ and
# tools/json2hugo.py turns it into content/docs/.
set -euo pipefail
cd "$(dirname "$0")/.."
LIB="$1"; REF="$2"
MJ_SHA=118949593691f6b3041aaaf3055b1e89d4f157c5   # lbl-srg/modelica-json master, 2026-12-02
MSL_TAG=v4.1.0
mkdir -p .cache
if [[ ! -f .cache/modelica-json/.installed-$MJ_SHA ]]; then
  rm -rf .cache/modelica-json
  git init -q .cache/modelica-json
  git -C .cache/modelica-json fetch -q --depth 1 https://github.com/lbl-srg/modelica-json.git "$MJ_SHA"
  git -C .cache/modelica-json -c advice.detachedHead=false checkout -q FETCH_HEAD
  (cd .cache/modelica-json && npm install --no-audit --no-fund --silent)
  touch .cache/modelica-json/.installed-$MJ_SHA
fi
if [[ ! -f .cache/msl/Modelica/package.mo ]]; then
  rm -rf .cache/msl-repo .cache/msl
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$MSL_TAG" https://github.com/modelica/ModelicaStandardLibrary.git .cache/msl-repo
  mkdir -p .cache/msl && mv .cache/msl-repo/Modelica .cache/msl-repo/ModelicaServices .cache/msl/ && rm -rf .cache/msl-repo
fi
rm -rf .cache/docs-json
export MODELICAPATH="$PWD/.cache/msl:$PWD/$LIB"
node .cache/modelica-json/app.js -i "$LIB/Requirements" -o json -d .cache/docs-json
if [[ -f tools/json2hugo.py ]]; then
  python3 -I tools/json2hugo.py --json .cache/docs-json/json --library "$LIB" --site . --repo MBILLC/Requirements --ref "$REF" --msl .cache/msl
else
  echo "tools/json2hugo.py missing: JSON written to .cache/docs-json, no pages generated"
fi

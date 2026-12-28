#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sha256sum --quiet -c SOURCES.sha256
work=$(mktemp -d)
echo "Workspace retained at $work"
mkdir -p "$work"/{src/{occt,freetype},deps/bin}
tar -xzf core.tar.gz -C "$work"
tar -xzf freetype.tar.gz --strip-components=1 -C "$work/src/freetype"
if [[ -n ${OCCT_SOURCE:-} ]]; then
    cp -a "$OCCT_SOURCE/." "$work/src/occt/"
else
    tar -xzf occt.tar.gz --strip-components=1 -C "$work/src/occt"
fi
sed 's@^clone() .*@clone() { test -f "$SRC/$2/CMakeLists.txt"; }@' "$work/core/scripts/deps/build-occt.sh" > "$work/build-local.sh"
grep '^clone()' "$work/build-local.sh"
! grep -q 'git clone' "$work/build-local.sh" || exit 1
bash -n "$work/build-local.sh"
test -f "$work/src/freetype/CMakeLists.txt"
test -f "$work/src/occt/CMakeLists.txt"
test -f "$work/core/src/web/CMakeLists.txt"
test -f "$work/core/tests/data/кронштейн.bzc"
if [[ ${1:-} == --prepare-only ]]; then exit 0; fi

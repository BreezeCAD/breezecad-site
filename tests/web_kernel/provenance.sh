#!/usr/bin/env bash
# Each core revision builds with its own dependency recipe. Stage everything
# outside the checkouts. Only the next runtime is used by the Desktop job.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
candidate=${1:?pass next or historical}
runtime="$RUNNER_TEMP/runtime"
mkdir -p "$runtime"
exec > >(tee "$RUNNER_TEMP/provenance.txt") 2>&1

for item in . core emsdk; do
  echo "$item $(git -C "$item" rev-parse HEAD)"
done
cat .deps/web/inputs.txt .deps/web/occt-build.txt
sha256sum core/scripts/{deps/build-occt,web/build}.sh
emcc --version
cmake --version
gzip --version

SOURCE_DATE_EPOCH=$(git -C core show -s --format=%ct HEAD)
export SOURCE_DATE_EPOCH
files=(breezecad-web.mjs breezecad-web.wasm.gz bracket.bzc)
build() {
  local label=$1 deps=${2:-"$PWD/.deps/web"}
  env -u GITHUB_REF_NAME bash core/scripts/web/build.sh "$deps" "$RUNNER_TEMP/build-$label" "$runtime/$label"
  gzip -t "$runtime/$label/breezecad-web.wasm.gz"
  cmp core/tests/data/кронштейн.bzc "$runtime/$label/bracket.bzc"
}

build "$candidate"
if [[ $candidate == next ]]; then
  build repeat
  for name in "${files[@]}"; do
    cmp "$runtime/next/$name" "$runtime/repeat/$name"
  done
  echo "PASS next, two clean builds with the same OCCT installation"
  (cd "$RUNNER_TEMP" && sha256sum runtime/next/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc} > next.sha256)
fi

for dir in preview/runtime "$runtime/$candidate"; do
  echo "$dir"
  sha256sum "$dir"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc}
  gzip -dc "$dir/breezecad-web.wasm.gz" | sha256sum
  wc -c "$dir"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc}
done
# Differences from a different revision are informative. A hash match would
# establish reproducibility, not who originally produced these files.
for name in "${files[@]}"; do
  if cmp -s "preview/runtime/$name" "$runtime/$candidate/$name"; then
    echo "$candidate $name identical to site"
  else
    echo "$candidate $name differs from site"
  fi
done
python3 tests/web_kernel/sections.py preview/runtime "$runtime/$candidate"
# A separate build tests whether the compiler's embedded source directory
# alone accounts for the historical discrepancy. Neither input is patched.
if [[ $candidate == historical ]]; then
  prefix=$(python3 tests/web_kernel/sections.py --occt-prefix preview/runtime "$runtime/historical")
  if [[ -n $prefix ]]; then
    test "$(git -C mapped/occt rev-parse HEAD)" = "$OCCT_SHA"
    test "$(git -C mapped/freetype rev-parse HEAD)" = "$FT_SHA"
    deps="$RUNNER_TEMP/mapped-deps"
    mkdir -p "$deps/bin"
    # The validated absolute prefix is only a compiler string replacement.
    # Keep the compiler transcript private, including on failure.
    SRC="$PWD/mapped" EMCC_CFLAGS="-ffile-prefix-map=$PWD/mapped/occt=$prefix" \
      bash core/scripts/deps/build-occt.sh web "$deps" > "$RUNNER_TEMP/mapped.log" 2>&1
    cat "$deps/occt-build.txt"
    build mapped "$deps"
    sha256sum "$runtime/mapped"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc}
    gzip -dc "$runtime/mapped/breezecad-web.wasm.gz" | sha256sum
    for name in "${files[@]}"; do
      cmp "preview/runtime/$name" "$runtime/mapped/$name"
    done
    echo "PASS historical rebuild with OCCT source path mapping, exact site runtime"
  else
    echo "No single OCCT source prefix explains the strings. Historical attribution unresolved."
  fi
fi
git diff --exit-code -- preview/runtime
git -C core diff --exit-code

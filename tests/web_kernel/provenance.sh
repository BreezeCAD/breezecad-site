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
  local label=$1
  env -u GITHUB_REF_NAME bash core/scripts/web/build.sh "$PWD/.deps/web" "$RUNNER_TEMP/build-$label" "$runtime/$label"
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
git diff --exit-code -- preview/runtime
git -C core diff --exit-code

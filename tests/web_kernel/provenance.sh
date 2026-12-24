#!/usr/bin/env bash
# Compare the shipped runtime with two independent build directories and a
# historical source candidate. Never write under preview/ or either checkout.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
runtime="$RUNNER_TEMP/runtime"
mkdir -p "$runtime"
exec > >(tee "$RUNNER_TEMP/provenance.txt") 2>&1

for item in . core historical emsdk; do
  echo "$item $(git -C "$item" rev-parse HEAD)"
done
cat .deps/web/inputs.txt .deps/web/occt-build.txt
sha256sum core/scripts/{deps/build-occt,web/build}.sh historical/scripts/{deps/build-occt,web/build}.sh
emcc --version
cmake --version
gzip --version

build() {
  local source=$1 label=$2
  echo "Building $label from $source"
  SOURCE_DATE_EPOCH=$(git -C "$source" show -s --format=%ct HEAD)
  export SOURCE_DATE_EPOCH
  env -u GITHUB_REF_NAME bash "$source/scripts/web/build.sh" "$PWD/.deps/web" "$RUNNER_TEMP/build-$label" "$runtime/$label"
  gzip -t "$runtime/$label/breezecad-web.wasm.gz"
  cmp "$source/tests/data/кронштейн.bzc" "$runtime/$label/bracket.bzc"
}

build core next
build core repeat
for name in breezecad-web.mjs breezecad-web.wasm.gz bracket.bzc; do
  cmp "$runtime/next/$name" "$runtime/repeat/$name"
done
echo "PASS next, two clean builds with the same OCCT installation"

# The historical checkout shares the next OCCT installation. Its own dependency
# script predates the STEP cleanup change. Equality is evidence, not an attestation.
build historical historical
for dir in preview/runtime "$runtime/next" "$runtime/repeat" "$runtime/historical"; do
  echo "$dir"
  sha256sum "$dir"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc}
  gzip -dc "$dir/breezecad-web.wasm.gz" | sha256sum
  wc -c "$dir"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc}
done
for candidate in next historical; do
  for name in breezecad-web.mjs breezecad-web.wasm.gz bracket.bzc; do
    if cmp -s "preview/runtime/$name" "$runtime/$candidate/$name"; then
      echo "$candidate $name identical to site"
    else
      echo "$candidate $name differs from site"
    fi
  done
done
git diff --exit-code -- preview/runtime
git -C core diff --exit-code
git -C historical diff --exit-code

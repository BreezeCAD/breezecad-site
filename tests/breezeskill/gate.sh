#!/usr/bin/env bash
# Run in a disposable directory using the pinned source kit.
set -euo pipefail
gate=$(cd "$(dirname "$0")" && pwd)
kit=$(cd "${1:?source kit directory}" && pwd)
unset GITHUB_REF_NAME
export PYTHONPATH="$kit" PYTHONDONTWRITEBYTECODE=1
cd "$kit"
bash prepare.sh --prepare-only | tee prepare-gate.log
work=$(sed -n 's/^Workspace retained at //p' prepare-gate.log)
test -d "$work/core/src/web"
cd "$work"
src=src/occt/src/FoundationClasses/TKernel/Standard/Standard_Failure.cxx
test -f "$src"
test "$(grep -c 'MAXIMUM_MEMORY=1073741824' core/src/web/CMakeLists.txt)" = 1
sed -i 's/MAXIMUM_MEMORY=1073741824/MAXIMUM_MEMORY=268435456/' core/src/web/CMakeLists.txt
grep MAXIMUM_MEMORY core/src/web/CMakeLists.txt
cat > marker.inc <<'END'
// QA only. Keep the test export out of distribution.
#include <emscripten/emscripten.h>
extern "C" EMSCRIPTEN_KEEPALIVE int bz_occt_relink_probe() { return 80256; }
END
if [[ ${2:-} == --prepare-only ]]; then echo 'PASS source preparation only'; exit 0; fi
: "${EMSDK:?activate pinned SDK}"
emcc --version | grep '4\.0\.23'
export SOURCE_DATE_EPOCH=1795395794 JOBS=${JOBS:-3}
SRC="$work/src" bash build-local.sh web "$work/deps" > deps.log 2>&1 || { tail -40 deps.log; exit 1; }
emcmake cmake -S core/src/web -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$work/deps" -DOpenCASCADE_DIR="$work/deps/lib/cmake/opencascade" \
  -DCMAKE_EXE_LINKER_FLAGS="-Wl,--Map=$work/link.map"
link() {
  mkdir "$1"
  cmake --build build --parallel "$JOBS" --verbose > "$1/link.log" 2>&1 || { tail -40 "$1/link.log"; exit 1; }
  mv link.map "$1/"
  grep -F 'Standard_Failure' "$1/link.map" > "$1/occt-symbols.txt"
  cp build/breezecad-web.mjs build/breezecad-web.wasm "$1/"
  gzip -n -9 -c "$1/breezecad-web.wasm" > "$1/breezecad-web.wasm.gz"
  cp core/tests/data/кронштейн.bzc "$1/bracket.bzc"
  python3 "$gate/memory.py" "$1"
  sha256sum "$1"/* > "$1.sha256"
}
link baseline
# Keep baseline inputs BEFORE the QA-only change. No Git metadata, CMake cache or environment dumps.
find build deps/lib -type f \( -name '*.o' -o -name '*.a' \) -print0 | sort -z > objects.list
tar -czf "$kit/objects.tar.gz" --null -T objects.list
tar -czf "$kit/core-256.tar.gz" core build-local.sh
cp "$src" original.cxx
cat marker.inc >> "$src"
cmake --build src/occt/build-web --parallel "$JOBS" > incremental.log 2>&1
cmake --install src/occt/build-web >> incremental.log 2>&1
# Force a relink without recompiling the application's unchanged objects.
mv build/breezecad-web.wasm first.wasm
mv build/breezecad-web.mjs first.mjs
link modified
if cmp -s baseline/breezecad-web.wasm modified/breezecad-web.wasm; then exit 1; fi
node --input-type=module <<'NODE'
import fs from 'node:fs'
for (const stage of ['baseline','modified']) {
  const {default: create} = await import('./'+stage+'/breezecad-web.mjs')
  const mod = await create({wasmBinary:fs.readFileSync(stage+'/breezecad-web.wasm')})
  const probe = mod._bz_occt_relink_probe
  if (stage === 'baseline' ? probe !== undefined : probe?.() !== 80256) throw Error(stage)
  console.log('PASS',stage,'OCCT marker',probe?.())
}
NODE
echo "QA only — files in $work. Review map and run browser gate on each copy."

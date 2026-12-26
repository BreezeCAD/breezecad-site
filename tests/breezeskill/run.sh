#!/usr/bin/env bash
set -euo pipefail
kit=$(cd "$(dirname "$0")" && pwd)
cd "$kit"
export PYTHONDONTWRITEBYTECODE=1
bash gate.sh "$kit"
work=$(sed -n 's/^Workspace retained at //p' prepare-gate.log)
mkdir -p "$OUT"/{kit,site/preview/runtime,site/assets/fonts,evidence}
cp *.tar.gz SOURCES.sha256 *.py *.sh *.lock *.json *.md *.patch retire-offline.js "$OUT/kit/"
cp -r preview "$OUT/kit/"
cp "$work"/{baseline,modified}.sha256 "$work/marker.inc" "$OUT/evidence/"
for name in baseline modified; do
  cp "$work/$name/link.map" "$OUT/evidence/$name.map"
  python3 -B memory.py "$work/$name" | tee "$OUT/evidence/$name.memory"
done
cp -r preview/. "$OUT/site/preview/"
cp "$work/baseline"/{breezecad-web.mjs,breezecad-web.wasm.gz,bracket.bzc} "$OUT/site/preview/runtime/"
cd "$GITHUB_WORKSPACE"
cp favicon.svg "$OUT/site/"
cp assets/mark.svg "$OUT/site/assets/"
cp assets/fonts/IBMPlexSans-Regular.woff "$OUT/site/assets/fonts/"
python3 "$kit/package.py"
# Never stage the live home page or the instrumented kernel for upload.
temp="$RUNNER_TEMP/smoke"
cp -r "$OUT/site" "$temp"
cp -r assets data "$temp/"
mkdir -p "$temp/en"
cp index.html "$temp/"
cp en/index.html "$temp/en/"
cd "$temp"
git apply "$kit/links.patch"
for test in verify boundary plate; do
  python3 -Bu "$kit/$test.py" | tee "$OUT/evidence/$test.log"
done
cp "$work/modified"/{breezecad-web.mjs,breezecad-web.wasm.gz} preview/runtime/
python3 -Bu "$kit/plate.py" | tee "$OUT/evidence/relinked.log"
cd "$OUT"
find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
sha256sum --quiet -c SHA256SUMS
sha256sum SBOM.cdx.json site/preview/runtime/* SHA256SUMS

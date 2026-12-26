#!/usr/bin/env bash
set -euo pipefail
# Only public, pinned inputs. Keep the web build subset of core.
while read -r name repo sha; do
  src="$RUNNER_TEMP/input-$name"
  git init -q "$src"
  git -C "$src" fetch -q --depth=1 "https://github.com/$repo.git" "$sha"
  test "$(git -C "$src" rev-parse FETCH_HEAD)" = "$sha"
  paths=()
  if [[ "$name" == core ]]; then
    paths=(LICENSE cmake scripts/deps/build-occt.sh scripts/web/build.sh
      src/{core,sketch,sheetmetal,document,assembly,kernel,web}
      third_party/{miniz,nlohmann,stb,monocypher,qrcodegen} tests/data/кронштейн.bzc)
  fi
  git -C "$src" archive --prefix="$name/" "$sha" "${paths[@]}" | gzip -n > "$name.tar.gz"
done < inputs.lock
sha256sum *.tar.gz > SOURCES.sha256
mkdir "$RUNNER_TEMP/sdk"
tar -xzf emsdk.tar.gz --strip-components=1 -C "$RUNNER_TEMP/sdk"
"$RUNNER_TEMP/sdk/emsdk" install 4.0.23
"$RUNNER_TEMP/sdk/emsdk" activate 4.0.23

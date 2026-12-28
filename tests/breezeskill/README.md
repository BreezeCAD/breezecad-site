# BreezeSkill 1.3.0-rc2-preflight2 · acceptance only

Isolated source fixture for BreezeCAD/breezecad#150. No Pages, deployment, server, remote agent or production links. No public distribution approval. The original browser kernel at core 54f4a9c is rebuilt with a 4096-page linear memory maximum. This does not cap total process RAM.

One draft update from a4e69248 only. A failed browser check remains red. A complete build can still be retained for diagnosis. Check evidence/check-status.txt before use. The artifact contains a baseline preview, corresponding source kit, original baseline objects, two link maps, marker source, SBOM and digests. The modified OCCT is for testing only. Memory failure is requested by growing an already positive memory by 4096 more pages in the test worker. The service worker headers are simulated. This does not establish production CSP, mobile compatibility or clearance to distribute.

## Relinking from the CI kit

Verify SHA256SUMS from the artifact root. Work on a disposable copy of kit outside any Git tree. Ubuntu 24.04, Ninja, Git, gzip, CMake 3.24+, Python 3.12 and Node via emsdk. Install the SDK from its pinned bootstrap archive (requires network) or use an existing activated 4.0.23 SDK.

```bash
mkdir sdk
tar xzf emsdk.tar.gz --strip-components=1 -C sdk
./sdk/emsdk install 4.0.23
./sdk/emsdk activate 4.0.23
source sdk/emsdk_env.sh
bash gate.sh "$PWD"
```

For another compatible OCCT source set OCCT_SOURCE to an absolute clean source directory before gate.sh. The printed work directory contains baseline and modified. Only the latter adds the exported QA function to Standard_Failure.cxx. For a browser comparison copy the paired mjs and wasm.gz from each directory to a separate disposable site/preview/runtime, then run plate.py from the site root with Playwright 1.49.1 and its Chromium installed. Never publish the marker variant.

The kit packs the source subset from inputs.lock used by this web target and the applied memory change in core-256.tar.gz. Rebuilding with gate.sh applies that change to the original core archive automatically. Preserve license and attribution notices. The static link requires separate review of LGPL 2.1 and the OCCT header exception, relinking rights and equivalent source access. Artifact retention is temporary. Review the maps and generated runtime dependencies before any distribution.

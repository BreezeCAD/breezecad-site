"""Compare raw WebAssembly sections, without executing or rewriting either file."""
from collections import Counter
import gzip
from pathlib import Path
import re
import sys


def sections(directory):
    with gzip.open(Path(directory) / "breezecad-web.wasm.gz") as stream:
        assert stream.read(8) == b"\x00asm\x01\x00\x00\x00"
        while tag := stream.read(1):
            size = 0
            for shift in range(0, 35, 7):  # unsigned LEB128 byte length
                byte = stream.read(1)[0]
                size |= (byte & 127) << shift
                if byte < 128:
                    break
            else:
                raise ValueError("invalid section length")
            payload = stream.read(size)
            assert len(payload) == size
            yield tag[0], payload


def data_summary(left, right):
    # Build paths may move static data. Compare printable strings without
    # logging private paths, executing a module or rewriting either input.
    def strings(data):
        return Counter(re.findall(rb"[\x20-\x7e]{8,}", data))

    def suffixes(items):
        return Counter(path.group() for item in items.elements()
                       if (path := re.search(rb"/(?:src|third_party|include|system)/[^ ]+\Z", item)))

    old, new = strings(left), strings(right)
    removed, added = old - new, new - old
    paths = suffixes(removed) & suffixes(added)
    for directory in ("core", "sources/occt", ".deps/web", "emsdk"):
        root = bytes(Path(directory).absolute()) + b"/"
        count = sum(root in s for s in added.elements())
        if count:
            print("WASM data strings mentioning runner directory", directory, count)
    print("WASM data printable strings removed/added", removed.total(), added.total(),
          "net bytes", sum(map(len, added.elements())) - sum(map(len, removed.elements())),
          "matching source path suffixes", paths.total())


def compare(site, candidate):
    names = "custom type import function table memory global export start element code data data-count tag".split()
    baseline = list(sections(site))
    rebuilt = list(sections(candidate))
    print("WASM section layout (site, rebuilt)", [t for t, _ in baseline], [t for t, _ in rebuilt])
    # Standard section IDs are unique. Custom sections can repeat and are
    # included in the complete ordered comparison below.
    before, after = dict(baseline), dict(rebuilt)
    for tag in sorted((before.keys() | after.keys()) - {0}):
        name = names[tag] if tag < len(names) else tag
        if tag not in before or tag not in after:
            print("WASM section", name, "added" if tag in after else "removed")
            continue
        first, second = before[tag], after[tag]
        print("WASM section", name, len(first), len(second), "same" if first == second else "different")
        if tag == 11 and first != second:
            data_summary(first, second)
    print("WASM section payloads", "identical" if baseline == rebuilt else "different")


if __name__ == "__main__":
    compare(*sys.argv[1:])

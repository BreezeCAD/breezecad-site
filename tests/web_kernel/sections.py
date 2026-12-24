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


def occt_prefix(left, right):
    # Only consider one literal directory change explaining every different
    # printable string. Do not print paths to the public log or open them.
    def strings(data):
        return Counter(re.findall(rb"[\x20-\x7e]{8,}", data))

    old, new = strings(left), strings(right)
    removed, added = old - new, new - old
    root = bytes(Path("sources/occt").absolute())
    print("WASM data printable strings removed/added", removed.total(), added.total(),
          "net bytes", sum(map(len, added.elements())) - sum(map(len, removed.elements())),
          "mentioning runner OCCT sources", sum(root in s for s in added.elements()), file=sys.stderr)
    if not (1 <= added.total() == removed.total() <= 32):
        return
    first = next(iter(added))
    before, sep, after = first.partition(root)
    if not sep or not after.startswith(b"/"):
        return
    for previous in removed:
        if not previous.startswith(before) or not previous.endswith(after):
            continue
        prefix = previous[len(before):-len(after)]
        if not re.fullmatch(rb"/[A-Za-z0-9_./+-]{1,180}", prefix):
            continue
        if Counter(s.replace(root, prefix) for s in added.elements()) == removed:
            return prefix.decode("ascii")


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
            if occt_prefix(first, second):
                print("WASM data has one consistent OCCT prefix substitution")
    print("WASM section payloads", "identical" if baseline == rebuilt else "different")


if __name__ == "__main__":
    if sys.argv[1] == "--occt-prefix":
        old, new = (dict(sections(d))[11] for d in sys.argv[2:])
        print(occt_prefix(old, new) or "")
    else:
        compare(*sys.argv[1:])

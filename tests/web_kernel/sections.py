"""Compare raw WebAssembly sections, without executing or rewriting either file."""
import gzip
from pathlib import Path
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


def compare(site, candidate):
    names = "custom type import function table memory global export start element code data data-count tag".split()
    baseline = list(sections(site))
    rebuilt = list(sections(candidate))
    print("WASM section layout (site, rebuilt)", [t for t, _ in baseline], [t for t, _ in rebuilt])
    for index, (left, right) in enumerate(zip(baseline, rebuilt)):
        tag, first = left
        other, second = right
        if tag == other:
            name = names[tag] if tag < len(names) else tag
            print("WASM section", index, name, len(first), len(second), "same" if first == second else "different")
    print("WASM section payloads", "identical" if baseline == rebuilt else "different")


if __name__ == "__main__":
    compare(*sys.argv[1:])

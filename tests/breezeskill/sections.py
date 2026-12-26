"""Read raw WebAssembly sections without executing or rewriting the module."""
import gzip
from pathlib import Path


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

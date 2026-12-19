#!/usr/bin/env python3
"""Stream-filter Indian aircraft traces out of an adsb.lol daily archive tar.

The daily release ships as a multi-part tar split (`tar.aa`, `tar.ab`).
Concatenated in order they form a single tar whose entries look like
`traces/<last-two-hex>/trace_full_<icao24>.json` — gzipped despite the
extension. This tool reads the tar as a *stream* (no 6 GB intermediate
extraction) and writes only Indian-registered aircraft traces
(ICAO24 0x800000-0x83FFFF) to the output directory, preserving the
relative layout that `reconstruct_rotations.py` expects.

Usage:
    python engine/tools/extract_indian_traces.py \
        --out-dir /tmp/ct-traces /tmp/ct-adsb/dec19.tar.aa /tmp/ct-adsb/dec19.tar.ab

Stdlib only.
"""

from __future__ import annotations

import argparse
import io
import sys
import tarfile
from pathlib import Path

INDIA_ICAO24_MIN = 0x800000
INDIA_ICAO24_MAX = 0x83FFFF


def extract_trace_name(member_name: str) -> str | None:
    """Return the lowercase icao24 hex if the member is an Indian trace."""
    normalized = member_name[2:] if member_name.startswith("./") else member_name
    parts = normalized.split("/")
    if len(parts) != 3 or parts[0] != "traces":
        return None
    filename = parts[2]
    if not (filename.startswith("trace_full_") and filename.endswith(".json")):
        return None
    hexpart = filename[len("trace_full_") : -len(".json")]
    try:
        value = int(hexpart, 16)
    except ValueError:
        return None
    if INDIA_ICAO24_MIN <= value <= INDIA_ICAO24_MAX:
        return hexpart.lower()
    return None


def filter_tar_stream(stream: io.BufferedIOBase, out_dir: Path) -> dict[str, int]:
    """Copy Indian trace members from a tar stream into out_dir.

    Bytes are copied raw (still gzipped) — no decompression cost.
    Tolerates truncated streams (partial archive downloads): members fully
    copied before the truncation point are valid; the final partial member
    is deleted so downstream never sees a corrupt trace.
    """
    stats = {"scanned": 0, "kept": 0, "bytes": 0, "truncated": 0}
    try:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                if not member.isfile():
                    continue
                stats["scanned"] += 1
                hexpart = extract_trace_name(member.name)
                if hexpart is None:
                    continue
                try:
                    source = tar.extractfile(member)
                except (tarfile.TarError, EOFError, OSError):
                    break
                if source is None:
                    continue
                normalized_name = member.name[2:] if member.name.startswith("./") else member.name
                target = out_dir / normalized_name
                target.parent.mkdir(parents=True, exist_ok=True)
                complete = True
                try:
                    with target.open("wb") as sink:
                        while True:
                            chunk = source.read(1024 * 256)
                            if not chunk:
                                break
                            sink.write(chunk)
                            stats["bytes"] += len(chunk)
                except (tarfile.TarError, EOFError, OSError):
                    complete = False
                if not complete:
                    target.unlink(missing_ok=True)
                    stats["truncated"] = 1
                    break
                stats["kept"] += 1
                if stats["kept"] % 200 == 0:
                    print(f"  kept {stats['kept']} traces ({stats['bytes'] / 1e6:.0f} MB)", file=sys.stderr)
    except (tarfile.TarError, EOFError, OSError) as exc:
        print(f"stream ended early ({type(exc).__name__}); keeping completed members", file=sys.stderr)
        stats["truncated"] = 1
    return stats


class ConcatenatedStream(io.RawIOBase):
    """Lazy concatenation of part files as one readable stream."""

    def __init__(self, paths: list[Path]):
        self._paths = paths
        self._index = 0
        self._current = None

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        while True:
            if self._current is None:
                if self._index >= len(self._paths):
                    return 0
                self._current = self._paths[self._index].open("rb")
                self._index += 1
            data = self._current.read(len(b))
            if data:
                b[: len(data)] = data
                return len(data)
            self._current.close()
            self._current = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parts", nargs="+", type=Path, help="tar parts in order (.aa .ab ...)")
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()

    for part in args.parts:
        if not part.exists():
            print(f"missing part: {part}", file=sys.stderr)
            return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    stream = io.BufferedReader(ConcatenatedStream(args.parts), buffer_size=1024 * 1024)
    stats = filter_tar_stream(stream, args.out_dir)
    print(
        f"scanned {stats['scanned']} members, kept {stats['kept']} indian traces "
        f"({stats['bytes'] / 1e6:.1f} MB)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

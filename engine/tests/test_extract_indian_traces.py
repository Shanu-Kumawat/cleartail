"""tests for the adsb.lol tar-stream extraction filter."""

from __future__ import annotations

import gzip
import io
import json
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from extract_indian_traces import extract_trace_name, filter_tar_stream  # noqa: E402


def make_tar(entries: dict[str, bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def gzipped_json(payload: dict) -> bytes:
    return gzip.compress(json.dumps(payload).encode())


def test_extract_trace_name_handles_dot_slash_prefix():
    assert extract_trace_name("./traces/1a/trace_full_801f2c.json") == "801f2c"
    assert extract_trace_name("./traces/ab/trace_full_a1b2c3.json") is None


def test_extract_trace_name_matches_indian_hexes():
    assert extract_trace_name("traces/1a/trace_full_801f2c.json") == "801f2c"
    assert extract_trace_name("traces/ff/trace_full_83ffff.json") == "83ffff"
    assert extract_trace_name("traces/00/trace_full_800000.json") == "800000"


def test_extract_trace_name_rejects_non_indian_and_non_traces():
    assert extract_trace_name("traces/ab/trace_full_a12345.json") is None  # us range
    assert extract_trace_name("traces/ab/trace_full_7f1234.json") is None
    assert extract_trace_name("traces/ab/other_file.json") is None
    assert extract_trace_name("README.txt") is None
    assert extract_trace_name("traces/ab/") is None


def test_filter_tar_stream_writes_only_indian_traces(tmp_path):
    indian_payload = gzipped_json({"icao": "801f2c", "trace": []})
    entries = {
        "traces/1f/trace_full_801f2c.json": indian_payload,
        "traces/ab/trace_full_a1b2c3.json": gzipped_json({"icao": "a1b2c3"}),
        "traces/cd/trace_full_7fcdef.json": gzipped_json({"icao": "7fcdef"}),
        "heatmap.bin": b"\x00" * 64,
    }
    stream = make_tar(entries)
    stats = filter_tar_stream(stream, tmp_path)
    assert stats["kept"] == 1
    assert stats["scanned"] == 4
    written = tmp_path / "traces" / "1f" / "trace_full_801f2c.json"
    assert written.exists()
    assert written.read_bytes() == indian_payload
    assert not (tmp_path / "traces" / "ab").exists()


def test_filter_tar_stream_handles_large_streaming_entries(tmp_path):
    payload = gzipped_json({"trace": [[0, 0, 0]] * 5000})
    entries = {f"traces/{i:02x}/trace_full_80{i:04x}.json": payload for i in range(20)}
    stats = filter_tar_stream(make_tar(entries), tmp_path)
    assert stats["kept"] == 20


def test_filter_tar_stream_survives_corrupt_member(tmp_path):
    # a tar with a zero-length non-trace entry first, then a valid trace
    entries = {
        "traces/zz/trace_full_garbage.json": b"",
        "traces/1f/trace_full_801f2c.json": gzipped_json({"icao": "801f2c"}),
    }
    stats = filter_tar_stream(make_tar(entries), tmp_path)
    assert stats["kept"] == 1

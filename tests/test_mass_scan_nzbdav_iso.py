from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "mass_scan_nzbdav.py"
SPEC = importlib.util.spec_from_file_location("mass_scan_nzbdav", SCRIPT_PATH)
assert SPEC and SPEC.loader
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


SECTOR = 2048


def make_record(name: str, extent: int, size: int, *, is_dir: bool) -> bytes:
    if name == "\x00":
        ident = b"\x00"
    elif name == "\x01":
        ident = b"\x01"
    else:
        ident = name.encode("ascii")
    length = 33 + len(ident)
    record = bytearray(length)
    record[0] = length
    record[1] = 0
    struct.pack_into("<I", record, 2, extent)
    struct.pack_into(">I", record, 6, extent)
    struct.pack_into("<I", record, 10, size)
    struct.pack_into(">I", record, 14, size)
    record[18:25] = b"\x00" * 7
    record[25] = 2 if is_dir else 0
    record[26] = 0
    record[27] = 0
    struct.pack_into("<H", record, 28, 1)
    struct.pack_into(">H", record, 30, 1)
    record[32] = len(ident)
    record[33 : 33 + len(ident)] = ident
    return bytes(record)


def pad_sector(payload: bytes) -> bytes:
    return payload + b"\x00" * (SECTOR - len(payload))


def build_sample_iso() -> bytes:
    data = bytearray(SECTOR * 40)
    pvd = bytearray(SECTOR)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    root_record = make_record("\x00", 20, SECTOR, is_dir=True)
    pvd[156 : 156 + len(root_record)] = root_record
    data[16 * SECTOR : 17 * SECTOR] = pvd

    root_dir = b"".join(
        [
            make_record("\x00", 20, SECTOR, is_dir=True),
            make_record("\x01", 20, SECTOR, is_dir=True),
            make_record("BDMV", 21, SECTOR, is_dir=True),
        ]
    )
    data[20 * SECTOR : 21 * SECTOR] = pad_sector(root_dir)

    bdmv_dir = b"".join(
        [
            make_record("\x00", 21, SECTOR, is_dir=True),
            make_record("\x01", 20, SECTOR, is_dir=True),
            make_record("STREAM", 22, SECTOR, is_dir=True),
        ]
    )
    data[21 * SECTOR : 22 * SECTOR] = pad_sector(bdmv_dir)

    stream_dir = b"".join(
        [
            make_record("\x00", 22, SECTOR, is_dir=True),
            make_record("\x01", 21, SECTOR, is_dir=True),
            make_record("00001.M2TS", 30, 1234, is_dir=False),
            make_record("00002.M2TS", 31, 5678, is_dir=False),
        ]
    )
    data[22 * SECTOR : 23 * SECTOR] = pad_sector(stream_dir)
    data[30 * SECTOR : 30 * SECTOR + 1234] = b"A" * 1234
    data[31 * SECTOR : 31 * SECTOR + 5678] = b"B" * 5678
    return bytes(data)


def test_parse_blu_ray_iso9660_sample_finds_bdmv_stream_candidates():
    sample = build_sample_iso()

    entries = scanner.parse_blu_ray_iso9660_sample(sample)

    assert [entry["path"] for entry in entries] == [
        "BDMV/STREAM/00001.M2TS",
        "BDMV/STREAM/00002.M2TS",
    ]
    assert scanner.select_iso_candidate(entries)["path"] == "BDMV/STREAM/00002.M2TS"


def test_extract_iso9660_path_bytes_returns_stream_payload():
    sample = build_sample_iso()

    extracted = scanner.extract_iso9660_path_bytes(sample, "BDMV/STREAM/00002.M2TS")

    assert extracted == b"B" * 5678

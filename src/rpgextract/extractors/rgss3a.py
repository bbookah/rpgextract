"""RGSS3A extractor — RPGMaker VX Ace encrypted archives.

Format reference:
  - 8-byte magic: b"RGSSAD\\x00\\x03"
  - 4-byte seed (little-endian); working key = (seed * 9 + 3) & 0xFFFFFFFF
  - Entry list, terminated by an entry whose offset XORs to 0:
      offset   : u32 ^ key
      size     : u32 ^ key
      file_key : u32 ^ key  (the per-file XOR seed for decrypting contents)
      name_len : u32 ^ key
      name     : name_len bytes, each byte ^ key_bytes[i % 4]
  - File content at `offset` (size bytes) is decrypted by XORing each
    little-endian u32 word against a rolling key seeded with file_key
    and advanced by `k = (k * 7 + 3) & 0xFFFFFFFF` after each word.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .base import Entry

MAGIC = b"RGSSAD\x00\x03"
MASK32 = 0xFFFFFFFF


@dataclass(frozen=True)
class _Record:
    name: str
    offset: int
    size: int
    file_key: int


class RGSS3AExtractor:
    engine = "vxace"

    def __init__(self, archive_path: Path):
        self.archive_path = Path(archive_path)
        self._records: list[_Record] | None = None

    def _load(self) -> list[_Record]:
        if self._records is not None:
            return self._records

        with self.archive_path.open("rb") as f:
            magic = f.read(8)
            if magic != MAGIC:
                raise ValueError(
                    f"Not an RGSS3A archive (magic={magic!r}): {self.archive_path}"
                )
            (seed,) = struct.unpack("<I", f.read(4))
            key = (seed * 9 + 3) & MASK32

            records: list[_Record] = []
            while True:
                header = f.read(16)
                if len(header) < 16:
                    break
                offset, size, file_key, name_len = (v ^ key for v in struct.unpack("<IIII", header))
                if offset == 0:
                    break
                raw_name = bytearray(f.read(name_len))
                if len(raw_name) != name_len:
                    raise ValueError("Truncated archive while reading entry name")
                key_bytes = struct.pack("<I", key)
                for i in range(name_len):
                    raw_name[i] ^= key_bytes[i & 3]
                name = raw_name.decode("utf-8", errors="replace")
                records.append(_Record(name=name, offset=offset, size=size, file_key=file_key))

        self._records = records
        return records

    def list(self) -> Iterator[Entry]:
        for r in self._load():
            yield Entry(name=r.name, size=r.size)

    def read(self, entry: Entry) -> bytes:
        for r in self._load():
            if r.name == entry.name:
                return self._decrypt(r)
        raise KeyError(entry.name)

    def _decrypt(self, record: _Record) -> bytes:
        with self.archive_path.open("rb") as f:
            f.seek(record.offset)
            raw = f.read(record.size)
        if len(raw) != record.size:
            raise ValueError(f"Truncated entry {record.name!r}")
        return _xor_stream(raw, record.file_key)


def _xor_stream(data: bytes, file_key: int) -> bytes:
    out = bytearray(data)
    key = file_key & MASK32
    n = len(out)
    for pos in range(0, n, 4):
        key_bytes = struct.pack("<I", key)
        chunk_end = min(pos + 4, n)
        for j in range(chunk_end - pos):
            out[pos + j] ^= key_bytes[j]
        key = (key * 7 + 3) & MASK32
    return bytes(out)


def sniff(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(8) == MAGIC
    except OSError:
        return False

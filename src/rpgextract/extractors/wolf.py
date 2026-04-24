"""Wolf RPG Editor `.wolf` archive extractor.

Wolf RPG archives are DXLib DX archives, encrypted with one of four default
keys depending on the editor version. We try each (decoder, key) pair until
one successfully decodes the archive. Extraction is bulk (to a temp dir,
like the Enigma extractor), then files are exposed via the Entry/list/read
API the rest of the pipeline uses.

The decoders live in `_dxarchive/` (vendored, see NOTICE.md there).
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Iterator

from ._dxarchive import v5, v6, v8
from .base import Entry

# Raw keyStrings (pre-keyCreate) that match the four published Wolf RPG
# Editor default keys, ordered oldest → newest. The decoder + key pairing
# reflects which DXLib archive version each editor release shipped with.
_ATTEMPTS: list[tuple[object, bytes, str]] = [
    (
        v5,
        bytes([0x0F, 0x53, 0xE1, 0x3E, 0x04, 0x37, 0x12, 0x17, 0x60, 0x0F, 0x53, 0xE1]),
        "DXArchive v5 / Wolf 1.01–2.02a",
    ),
    (
        v5,
        bytes([0x4C, 0xD9, 0x2A, 0xB7, 0x28, 0x9B, 0xAC, 0x07, 0x3E, 0x77, 0xEC, 0x4C]),
        "DXArchive v5 / Wolf 2.10",
    ),
    (v6, b"8P@(rO!p;s58", "DXArchive v6 / Wolf 2.20–2.24"),
    (v8, b"WLFRPrO!p(;s5((8P@((UFWlu$#5(=", "DXArchive v8 / Wolf 2.25–2.81"),
]


def sniff(path: Path) -> bool:
    """Cheap check — we trust the `.wolf` extension (there's no unencrypted
    magic we can peek at without doing a keyCreate per candidate key)."""
    return path.suffix.lower() == ".wolf" and path.is_file()


class WolfExtractor:
    """Extract one `.wolf` archive via the vendored DXArchive decoders."""

    engine = "wolf"

    def __init__(self, archive_path: Path, extract_to: Path | None = None):
        self.archive_path = Path(archive_path)
        self._owned_tmp: tempfile.TemporaryDirectory | None = None
        self._root: Path | None = Path(extract_to) if extract_to else None
        self._extracted = False
        self._matched_label: str | None = None

    def _ensure_extracted(self) -> Path:
        if self._extracted and self._root is not None:
            return self._root
        if self._root is None:
            self._owned_tmp = tempfile.TemporaryDirectory(prefix="rpgextract-wolf-")
            self._root = Path(self._owned_tmp.name)
        self._root.mkdir(parents=True, exist_ok=True)

        last_error: Exception | None = None
        for module, key, label in _ATTEMPTS:
            attempt_dir = self._root / "_try"
            if attempt_dir.exists():
                shutil.rmtree(attempt_dir, ignore_errors=True)
            attempt_dir.mkdir()
            try:
                ok = _run_decoder(module, self.archive_path, attempt_dir, bytearray(key))
            except Exception as exc:  # noqa: BLE001 — upstream raises parse errors for wrong-key attempts
                last_error = exc
                continue
            if ok and any(attempt_dir.rglob("*")):
                for child in attempt_dir.iterdir():
                    child.rename(self._root / child.name)
                attempt_dir.rmdir()
                self._matched_label = label
                self._extracted = True
                return self._root

        raise RuntimeError(
            f"could not decrypt {self.archive_path.name} with any known Wolf RPG "
            f"default key (last error: {last_error!r})"
        )

    @property
    def matched_variant(self) -> str | None:
        return self._matched_label

    def list(self) -> Iterator[Entry]:
        root = self._ensure_extracted()
        for path in sorted(root.rglob("*")):
            if path.is_file():
                rel = path.relative_to(root).as_posix()
                yield Entry(name=rel, size=path.stat().st_size)

    def read(self, entry: Entry) -> bytes:
        root = self._ensure_extracted()
        return (root / entry.name).read_bytes()

    def path_of(self, entry: Entry) -> Path:
        root = self._ensure_extracted()
        return root / entry.name

    def close(self) -> None:
        if self._owned_tmp is not None:
            self._owned_tmp.cleanup()
            self._owned_tmp = None
            self._root = None
            self._extracted = False

    def __enter__(self) -> "WolfExtractor":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _run_decoder(module, archive_path: Path, out_dir: Path, key: bytearray) -> bool:
    """v5/v6 expose `decodeArchive`; v8 requires loadArchive + extractAll."""
    arc = module.DXArchive()
    if hasattr(arc, "decodeArchive"):
        return bool(
            arc.decodeArchive(
                archivePath=archive_path,
                outputPath=out_dir,
                only_game_dat=False,
                keyString_=key,
            )
        )
    loaded = arc.loadArchive(archivePath=archive_path, outputPath=out_dir, keyString_=key)
    if not loaded:
        return False
    arc.extractAll()
    return True

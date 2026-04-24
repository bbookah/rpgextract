"""Enigma Virtual Box extractor — wraps `evbunpack`.

EVB packs files into the PE executable. The format is proprietary and has
multiple version-specific layouts, so rather than reimplement the parser
we call the maintained `evbunpack` library as a subprocess. Files are
extracted once to a temp dir and then exposed through the Entry/read API.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterator

from .base import Entry

EVB_SIGNATURE = b"EVB\x00"


def sniff(exe_path: Path) -> bool:
    """Check if a PE looks Enigma-bundled by searching for the "EVB\\x00" marker.

    The marker typically sits in the early sections; we scan a single head
    window rather than the whole file for speed (400MB files are common).
    """
    try:
        size = exe_path.stat().st_size
    except OSError:
        return False
    if size < 100_000:
        return False
    try:
        with exe_path.open("rb") as f:
            head = f.read(min(size, 16_000_000))
            if EVB_SIGNATURE in head:
                return True
            if size > 16_000_000:
                tail_window = min(size, 8_000_000)
                f.seek(size - tail_window)
                return EVB_SIGNATURE in f.read()
            return False
    except OSError:
        return False


class EnigmaExtractor:
    engine = "enigma"

    def __init__(
        self,
        exe_path: Path,
        pe_variant: str = "9_70",
        extract_to: Path | None = None,
    ):
        self.exe_path = Path(exe_path)
        self.pe_variant = pe_variant
        self._owned_tmp: tempfile.TemporaryDirectory | None = None
        self._root: Path | None = Path(extract_to) if extract_to else None
        self._extracted = False

    def _ensure_extracted(self) -> Path:
        if self._extracted and self._root is not None:
            return self._root
        if self._root is None:
            self._owned_tmp = tempfile.TemporaryDirectory(prefix="rpgextract-evb-")
            self._root = Path(self._owned_tmp.name)
        self._root.mkdir(parents=True, exist_ok=True)

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "evbunpack",
                "--log-level",
                "WARNING",
                "--ignore-pe",
                "-pe",
                self.pe_variant,
                str(self.exe_path),
                str(self._root),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"evbunpack failed (returncode={result.returncode}): {result.stderr.strip()}"
            )
        self._extracted = True
        return self._root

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
        """Return the on-disk path for an entry (so callers can copy2 instead of read+write)."""
        root = self._ensure_extracted()
        return root / entry.name

    def close(self) -> None:
        if self._owned_tmp is not None:
            self._owned_tmp.cleanup()
            self._owned_tmp = None
            self._root = None
            self._extracted = False

    def __enter__(self) -> "EnigmaExtractor":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

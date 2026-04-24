from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol


@dataclass(frozen=True)
class Entry:
    """A single extractable file within a game archive."""

    name: str
    size: int

    @property
    def path(self) -> Path:
        return Path(self.name.replace("\\", "/"))


class Extractor(Protocol):
    """Protocol all engine-specific extractors implement."""

    engine: str

    def list(self) -> Iterator[Entry]:
        ...

    def read(self, entry: Entry) -> bytes:
        ...

"""Filter out stock RTP audio files by SHA-256 hash.

Manifests live at `~/.config/rpgextract/manifests/<engine>.json` (populated by
`rpgextract bootstrap-rtp`) and look like:

    {
      "engine": "vxace",
      "filenames": ["Audio/BGM/Battle1.ogg", ...],
      "hashes": {"<sha256hex>": "Audio/BGM/Battle1.ogg", ...}
    }

Only the hash set is consulted at filter time: a dev's custom override at a
stock filename must not be filtered, and a renamed stock file must still be
caught. The filenames list is kept in the manifest purely for humans reading
the JSON and for `bootstrap-rtp` diagnostics.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Manifest:
    engine: str
    hashes: frozenset[str]  # sha256 hex digests


def user_manifest_path(engine: str) -> Path:
    """Return the per-user manifest path for `engine`.

    Honors XDG_CONFIG_HOME, else falls back to ~/.config/.
    """
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "rpgextract" / "manifests" / f"{engine}.json"


@lru_cache(maxsize=16)
def load(engine: str) -> Manifest | None:
    path = user_manifest_path(engine)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    hashes_field = data.get("hashes", {})
    if isinstance(hashes_field, dict):
        hashes = frozenset(h.lower() for h in hashes_field.keys())
    else:
        hashes = frozenset(h.lower() for h in hashes_field)
    return Manifest(engine=engine, hashes=hashes)


def source_label(engine: str) -> str | None:
    """Which manifest file is in use, for diagnostic output."""
    path = user_manifest_path(engine)
    return str(path) if path.is_file() else None


def is_stock(data: bytes, engine: str) -> bool:
    """True if `data`'s SHA-256 is in the engine's RTP hash manifest."""
    m = load(engine)
    if m is None:
        return False
    return hashlib.sha256(data).hexdigest() in m.hashes


def build_manifest(rtp_dir: Path | str, engine: str) -> dict:
    """Walk an RTP audio tree and produce a manifest dict ready for JSON dump.

    `rtp_dir` should be the root containing Audio/ (BGM, BGS, ME, SE).
    """
    root = Path(rtp_dir)
    if not root.is_dir():
        raise NotADirectoryError(root)

    # Find the nearest ancestor of an Audio/ subtree and use it as the base,
    # so paths stored in the manifest are relative to it (e.g. "Audio/BGM/..").
    audio_dirs = [p for p in root.rglob("Audio") if p.is_dir()]
    if audio_dirs:
        # Pick the shallowest Audio/ dir (smallest depth) and use its parent.
        audio_dirs.sort(key=lambda p: len(p.relative_to(root).parts))
        base = audio_dirs[0].parent
    else:
        base = root

    hashes: dict[str, str] = {}
    filenames: list[str] = []
    seen: set[str] = set()

    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(base).as_posix()
        except ValueError:
            rel = path.name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        hashes[digest] = rel
        filenames.append(rel)

    return {
        "engine": engine,
        "filenames": filenames,
        "hashes": hashes,
    }

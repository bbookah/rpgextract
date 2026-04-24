"""Detect the RPGMaker engine and archive(s) in a game directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .extractors import enigma, rgss3a, wolf


@dataclass
class Detection:
    engine: str  # "xp", "vx", "vxace", "mv", "mz", "wolf", "unknown"
    game_dir: Path
    archives: list[Path] = field(default_factory=list)
    loose_audio_dirs: list[Path] = field(default_factory=list)
    exe: Path | None = None
    enigma_bundled: bool = False
    notes: list[str] = field(default_factory=list)


def detect(game_dir: Path) -> Detection:
    game_dir = game_dir.resolve()
    if not game_dir.is_dir():
        raise NotADirectoryError(game_dir)

    archives: list[Path] = []
    loose_audio: list[Path] = []
    exe: Path | None = None
    notes: list[str] = []
    engine = "unknown"

    for child in game_dir.iterdir():
        name = child.name.lower()
        if child.is_file():
            if name.endswith(".rgss3a") and rgss3a.sniff(child):
                archives.append(child)
                engine = "vxace"
            elif name.endswith(".rgss2a"):
                archives.append(child)
                engine = "vx"
            elif name.endswith(".rgssad"):
                archives.append(child)
                if engine == "unknown":
                    engine = "xp"
            elif name == "game.exe":
                exe = child

    # Wolf RPG games keep their archives in Data/, not at the game root.
    if engine == "unknown":
        data_dir = game_dir / "Data"
        if data_dir.is_dir():
            wolf_archives = sorted(p for p in data_dir.iterdir() if wolf.sniff(p))
            if wolf_archives:
                archives.extend(wolf_archives)
                engine = "wolf"

    audio_dir = game_dir / "Audio"
    if audio_dir.is_dir():
        loose_audio.append(audio_dir)

    enigma_bundled = False
    if exe is not None and enigma.sniff(exe):
        enigma_bundled = True
        notes.append(
            f"Game.exe ({exe.stat().st_size / 1e6:.0f} MB) is Enigma Virtual Box bundled — "
            "will unpack bundled resources during extract."
        )

    return Detection(
        engine=engine,
        game_dir=game_dir,
        archives=archives,
        loose_audio_dirs=loose_audio,
        exe=exe,
        enigma_bundled=enigma_bundled,
        notes=notes,
    )

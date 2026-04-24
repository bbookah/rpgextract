"""rpgextract CLI entry point."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from .detect import Detection, detect
from .extractors import EnigmaExtractor, RGSS3AExtractor, WolfExtractor
from .rtp import filter as rtp_filter

AUDIO_EXTS = {".ogg", ".mp3", ".wav", ".m4a", ".flac", ".opus"}
MUSIC_SUBDIRS = {"bgm", "me"}  # background music + musical effects


def _open_archive_sources(det: Detection) -> list[tuple[object, str]]:
    """Open every archive in `det` and return (extractor, prefix) pairs.

    `prefix` is prepended to each entry's relative name. For Wolf RPG that's
    the archive stem (BGM.wolf → "BGM/") so music-folder filtering and the
    output layout make sense; for RGSS archives the entries already carry
    their own Audio/ prefix so we pass "".
    """
    sources: list[tuple[object, str]] = []
    if det.engine == "vxace":
        if not det.archives:
            raise SystemExit("VX Ace detected but no .rgss3a archive found")
        sources.append((RGSS3AExtractor(det.archives[0]), ""))
    elif det.engine == "wolf":
        if not det.archives:
            raise SystemExit("Wolf RPG detected but no .wolf archives found")
        for arc in det.archives:
            sources.append((WolfExtractor(arc), f"{arc.stem}/"))
    elif det.archives:
        raise SystemExit(f"Engine {det.engine!r} not yet supported")
    return sources


def _passes_type_filters(name: str, args: argparse.Namespace) -> bool:
    path = Path(name.replace("\\", "/"))
    suffix = path.suffix.lower()
    if args.audio_only and suffix not in AUDIO_EXTS:
        return False
    if args.music_only:
        if suffix not in AUDIO_EXTS:
            return False
        parts = [p.lower() for p in path.parts]
        if not any(p in MUSIC_SUBDIRS for p in parts):
            return False
    return True


def _collect_loose(det: Detection) -> list[tuple[Path, str]]:
    """Return (source_path, archive-style relative name) for loose audio files."""
    out: list[tuple[Path, str]] = []
    for root in det.loose_audio_dirs:
        for path in root.rglob("*"):
            if path.is_file():
                rel = path.relative_to(det.game_dir).as_posix()
                out.append((path, rel))
    return out


def _cmd_detect(args: argparse.Namespace) -> int:
    det = detect(Path(args.game_dir))
    print(f"game_dir: {det.game_dir}")
    print(f"engine:   {det.engine}")
    if det.archives:
        print("archives:")
        for a in det.archives:
            print(f"  {a.name} ({a.stat().st_size / 1e6:.1f} MB)")
    if det.loose_audio_dirs:
        print("loose audio dirs:")
        for d in det.loose_audio_dirs:
            print(f"  {d.relative_to(det.game_dir)}")
    if det.exe is not None:
        tag = " [Enigma Virtual Box]" if det.enigma_bundled else ""
        print(f"exe: {det.exe.name} ({det.exe.stat().st_size / 1e6:.1f} MB){tag}")
    for note in det.notes:
        print(f"note: {note}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    det = detect(Path(args.game_dir))
    sources = _open_archive_sources(det)
    count = 0
    try:
        for extractor, prefix in sources:
            for e in extractor.list():
                name = prefix + e.name
                if not _passes_type_filters(name, args):
                    continue
                print(f"{e.size:>10}  {name}")
                count += 1
    finally:
        for extractor, _ in sources:
            if hasattr(extractor, "close"):
                extractor.close()
    print(f"# {count} entr{'y' if count == 1 else 'ies'}", file=sys.stderr)
    return 0


def _announce_rtp_mode(args: argparse.Namespace, engine: str) -> bool:
    """Print a status line about RTP filtering. Returns True if filter is active."""
    if args.include_rtp:
        return False
    label = rtp_filter.source_label(engine)
    if label is None:
        print(
            f"warning: no RTP manifest for engine {engine!r} — nothing will be filtered. "
            f"Run `rpgextract bootstrap-rtp {engine} <rtp-installer-or-dir>` to enable "
            "hash-based filtering, or pass --include-rtp to silence this warning.",
            file=sys.stderr,
        )
        return False
    print(f"rtp filter: hash-based ({label})", file=sys.stderr)
    return True


def _cmd_extract(args: argparse.Namespace) -> int:
    det = detect(Path(args.game_dir))
    out_dir = Path(args.output).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    for note in det.notes:
        print(f"note: {note}", file=sys.stderr)

    filter_rtp = _announce_rtp_mode(args, det.engine)
    total = 0
    skipped_rtp = 0

    sources = _open_archive_sources(det)
    try:
        for extractor, prefix in sources:
            for e in extractor.list():
                name = prefix + e.name
                if not _passes_type_filters(name, args):
                    continue
                data = extractor.read(e)
                if filter_rtp and rtp_filter.is_stock(data, det.engine):
                    skipped_rtp += 1
                    continue
                dest = out_dir / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                total += 1
                if args.verbose:
                    print(f"  {name}")
    finally:
        for extractor, _ in sources:
            if hasattr(extractor, "close"):
                extractor.close()

    # Enigma Virtual Box bundle (files packed inside Game.exe).
    if det.enigma_bundled and det.exe is not None and not args.skip_enigma:
        print(f"unpacking Enigma Virtual Box bundle from {det.exe.name} ...", file=sys.stderr)
        with EnigmaExtractor(det.exe, pe_variant=args.pe_variant) as evb:
            for e in evb.list():
                if not _passes_type_filters(e.name, args):
                    continue
                src_path = evb.path_of(e)
                if filter_rtp and rtp_filter.is_stock(src_path.read_bytes(), det.engine):
                    skipped_rtp += 1
                    continue
                dest = out_dir / e.path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dest)
                total += 1
                if args.verbose:
                    print(f"  {e.name} (evb)")

    # Loose files alongside the archive (e.g., Audio/VOICE in the sample game).
    for src, rel in _collect_loose(det):
        if not _passes_type_filters(rel, args):
            continue
        if filter_rtp and rtp_filter.is_stock(src.read_bytes(), det.engine):
            skipped_rtp += 1
            continue
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        total += 1
        if args.verbose:
            print(f"  {rel} (loose)")

    print(f"extracted {total} file(s) to {out_dir}", file=sys.stderr)
    if filter_rtp:
        print(f"skipped {skipped_rtp} RTP stock file(s)", file=sys.stderr)
    return 0


def _add_filter_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--audio-only", action="store_true", help="include only audio files")
    p.add_argument(
        "--music-only",
        action="store_true",
        help="include only BGM/ME tracks (implies --audio-only)",
    )
    p.add_argument(
        "--include-rtp",
        action="store_true",
        help="include stock RTP files (filtered out by default)",
    )


RTP_DOWNLOAD_HINT = (
    "The official VX Ace RTP installer is a free download from "
    "https://www.rpgmakerweb.com/run-time-package"
)


def _has_audio(root: Path) -> bool:
    return any(p.is_dir() for p in root.rglob("Audio"))


def _find_inno_installer(root: Path) -> Path | None:
    """Return the path to the first Inno-looking .exe with matching .bin payloads."""
    for exe in root.rglob("*.exe"):
        stem = exe.with_suffix("")
        # Inno splits payload across Setup-1.bin, Setup-2.bin, etc.
        if any(exe.parent.glob(f"{stem.name}-*.bin")):
            return exe
    return None


def _require_innoextract() -> None:
    if shutil.which("innoextract") is None:
        raise SystemExit(
            "error: innoextract not found. Install it (e.g. `sudo apt install "
            "innoextract` on Debian/Ubuntu) and retry, or pre-extract the "
            "installer and pass the directory instead."
        )


def _extract_zip(src: Path, dest: Path) -> None:
    with zipfile.ZipFile(src) as z:
        z.extractall(dest)


def _extract_inno(exe: Path, dest: Path) -> None:
    _require_innoextract()
    subprocess.run(
        ["innoextract", "--silent", "-d", str(dest), str(exe)],
        check=True,
    )


def _stage_source(src: Path, stage: Path) -> Path:
    """Make the RTP source available as a directory containing Audio/.

    Handles nested installer layouts — e.g. a .zip whose contents are an
    Inno Setup installer (Setup.exe + Setup-1.bin), which itself needs to
    be unpacked to reveal the real RTP files.
    """
    if src.is_dir():
        stage_root = src
    else:
        suffix = src.suffix.lower()
        if suffix == ".zip":
            _extract_zip(src, stage)
        elif suffix == ".exe":
            _extract_inno(src, stage)
        else:
            raise SystemExit(
                f"error: don't know how to handle source: {src} "
                "(expected a directory, .zip, or Inno Setup .exe)"
            )
        stage_root = stage

    # Drill through any number of nested Inno installers until Audio/ appears.
    for depth in range(4):
        if _has_audio(stage_root):
            return stage_root
        nested = _find_inno_installer(stage_root)
        if nested is None:
            break
        print(
            f"nested installer detected ({nested.name}); unpacking with innoextract...",
            file=sys.stderr,
        )
        next_stage = stage / f"nested-{depth}"
        next_stage.mkdir(parents=True, exist_ok=True)
        _extract_inno(nested, next_stage)
        stage_root = next_stage

    if not _has_audio(stage_root):
        raise SystemExit(
            f"error: couldn't find Audio/ anywhere under {src}. "
            "If this is a non-standard installer, extract it manually and pass the directory."
        )
    return stage_root


def _cmd_bootstrap_rtp(args: argparse.Namespace) -> int:
    src = Path(args.source)
    if not src.exists():
        print(f"error: source does not exist: {src}", file=sys.stderr)
        if args.engine == "vxace":
            print(RTP_DOWNLOAD_HINT, file=sys.stderr)
        return 1

    out_path = Path(args.output) if args.output else rtp_filter.user_manifest_path(args.engine)

    with tempfile.TemporaryDirectory(prefix="rpgextract-rtp-") as tmp:
        work = _stage_source(src, Path(tmp))
        manifest = rtp_filter.build_manifest(work, engine=args.engine)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    rtp_filter.load.cache_clear()

    print(
        f"wrote manifest for {args.engine}: {len(manifest['filenames'])} files, "
        f"{len(manifest['hashes'])} unique hashes → {out_path}",
        file=sys.stderr,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rpgextract",
        description="Extract music from RPGMaker games for archival purposes.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_detect = sub.add_parser("detect", help="identify engine and archives in a game dir")
    p_detect.add_argument("game_dir")
    p_detect.set_defaults(func=_cmd_detect)

    p_list = sub.add_parser("list", help="list files inside a game's archive")
    p_list.add_argument("game_dir")
    _add_filter_flags(p_list)
    p_list.set_defaults(func=_cmd_list)

    p_extract = sub.add_parser("extract", help="extract files to an output directory")
    p_extract.add_argument("game_dir")
    p_extract.add_argument("-o", "--output", required=True, help="output directory")
    p_extract.add_argument("-v", "--verbose", action="store_true")
    p_extract.add_argument(
        "--skip-enigma",
        action="store_true",
        help="do not unpack Enigma Virtual Box bundled resources",
    )
    p_extract.add_argument(
        "--pe-variant",
        default="9_70",
        choices=["10_70", "9_70", "7_80"],
        help="evbunpack PE variant (default: 9_70; try others if extraction fails)",
    )
    _add_filter_flags(p_extract)
    p_extract.set_defaults(func=_cmd_extract)

    p_boot = sub.add_parser(
        "bootstrap-rtp",
        help="populate an RTP hash manifest from an installer, zip, or directory",
        description=(
            "Populate an RTP hash manifest from a local RTP source. Accepts a "
            "directory, a .zip archive, or an Inno Setup installer .exe (which "
            "is extracted via innoextract). Writes by default to "
            "~/.config/rpgextract/manifests/<engine>.json; the CLI picks that up "
            "automatically. " + RTP_DOWNLOAD_HINT
        ),
    )
    p_boot.add_argument(
        "engine",
        choices=["xp", "vx", "vxace", "mv", "mz"],
        help="engine this RTP belongs to",
    )
    p_boot.add_argument("source", help="directory, .zip, or Inno Setup .exe")
    p_boot.add_argument(
        "-o",
        "--output",
        help="manifest output path (default: ~/.config/rpgextract/manifests/<engine>.json)",
    )
    p_boot.set_defaults(func=_cmd_bootstrap_rtp)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

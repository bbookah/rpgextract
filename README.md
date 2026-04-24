# rpgextract

A CLI for extracting music (and other assets) from RPG Maker and Wolf RPG
Editor games. Built for archival / preservation work on legally-owned copies.

## What it handles

| Engine | Packaging | Notes |
| --- | --- | --- |
| RPG Maker VX Ace | `Game.rgss3a` | Native XOR-stream decryption |
| RPG Maker VX | `Game.rgss2a` | Detected, uses same archive path |
| RPG Maker XP | `Game.rgssad` | Detected, uses same archive path |
| Enigma Virtual Box bundles | `Game.exe` with `EVB\0` marker | Subprocesses the maintained [`evbunpack`](https://pypi.org/project/evbunpack/) |
| Wolf RPG Editor | `Data/*.wolf` | Tries each of the 4 published default keys via vendored DXArchive v5/v6/v8 decoders |
| RPG Maker MV / MZ | — | Not yet supported |

On top of raw extraction, rpgextract filters out **stock RTP audio files**
by SHA-256 hash so the output directory only contains music the developer
actually added to the game.

## Install

Requires Python 3.10+. On Linux, `innoextract` is needed for `bootstrap-rtp`
against Inno Setup installers.

```bash
python -m venv .venv
.venv/bin/pip install -e .
```

The console entry point is `rpgextract`.

## Usage

### Identify a game

```bash
rpgextract detect /path/to/game-dir
```

Prints the detected engine, the archives found, whether the exe is Enigma-
bundled, and any notes.

### Extract everything (music only by default of the audio filter)

```bash
rpgextract extract /path/to/game-dir -o out/
rpgextract extract /path/to/game-dir -o out/ --music-only
rpgextract extract /path/to/game-dir -o out/ --audio-only
```

By default stock RTP files are filtered out (hash-based). Pass
`--include-rtp` to keep them, or run `bootstrap-rtp` first (see below) to
populate the hash manifest.

Flags:

| Flag | Effect |
| --- | --- |
| `--audio-only` | Keep only files with audio extensions (`.ogg`, `.mp3`, `.wav`, …) |
| `--music-only` | Like `--audio-only` but restricted to `BGM/` and `ME/` subtrees (implicit for Wolf archives named `BGM.wolf`, `ME.wolf`) |
| `--include-rtp` | Don't filter stock RTP files |
| `--skip-enigma` | Don't unpack Enigma Virtual Box bundles even if detected |
| `--pe-variant` | evbunpack PE variant (default `9_70`; try `10_70` or `7_80` if extraction fails) |
| `-v` / `--verbose` | Print each file as it's written |

### List an archive without extracting

```bash
rpgextract list /path/to/game-dir --music-only
```

### Build an RTP hash manifest

Pointing at the official RTP installer (or an already-extracted copy) gives
the filter an authoritative list of stock files by hash, so dev-overridden
stock filenames are *not* treated as stock.

```bash
# From the official Inno Setup installer:
rpgextract bootstrap-rtp vxace RPGVXAce_RTP.exe

# From a .zip:
rpgextract bootstrap-rtp vxace RPGVXAce_RTP.zip

# From an already-extracted directory:
rpgextract bootstrap-rtp vxace /path/to/rtp-dir
```

The manifest is written to `~/.config/rpgextract/manifests/<engine>.json`
(honours `XDG_CONFIG_HOME`). The extract command picks it up automatically
on the next run.

## Project layout

```
src/rpgextract/
  cli.py                 # argparse entry point
  detect.py              # engine / archive sniffing
  extractors/
    base.py              # Entry dataclass + Extractor protocol
    rgss3a.py            # VX Ace archive decryption
    enigma.py            # evbunpack subprocess wrapper
    wolf.py              # Wolf RPG adapter
    _dxarchive/          # vendored DXArchive v5/v6/v8 decoders (see NOTICE.md)
  rtp/
    filter.py            # hash-based stock filter + manifest loader
```

## Attribution

The Wolf RPG decoders under `src/rpgextract/extractors/_dxarchive/` are
vendored from [Wolf_RPG_Decompyler](https://github.com/Daviid-P/Wolf_RPG_Decompyler),
itself a Python port of the DXLib DXArchive format. See
[`NOTICE.md`](src/rpgextract/extractors/_dxarchive/NOTICE.md) for details.

Enigma Virtual Box extraction is delegated to
[`evbunpack`](https://github.com/mos9527/evbunpack).

The official RPG Maker RTP installer is a free download from
<https://www.rpgmakerweb.com/run-time-package>.

## Legal

This tool only works on games you already own. It does not bypass any DRM
that isn't already trivially bypassed by the engine's own runtime (the
archive keys and encryption schemes here are the ones the games themselves
use to read their own data). Don't redistribute extracted audio.

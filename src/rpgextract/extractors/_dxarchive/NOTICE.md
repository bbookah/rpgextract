# Vendored: Wolf_RPG_Decompyler

The modules in this directory (`v5.py`, `v6.py`, `v8.py`, `huffman.py`) are
vendored from:

  https://github.com/Daviid-P/Wolf_RPG_Decompyler
  (commit 08bee3d, "black formatter")

Upstream is a Python port of DXLib's DXArchive + Huffman decoders, itself
derived from the open DXLib library by Ryota Yamasaki
(https://dxlib.xsrv.jp/). The upstream repository does not publish an
explicit license file.

Modifications made at vendor time:
  * Renamed `DXArchive.py` / `DXArchive5.py` / `DXArchive6.py` to
    `v8.py` / `v5.py` / `v6.py` so the version is obvious at the import site.
  * Removed the package-level `decompile_wolf` helper (we drive the
    decoders from `rpgextract/extractors/wolf.py` instead).
  * Quieted `SyntaxWarning: invalid escape sequence` in docstrings.

These modules are called only from `rpgextract.extractors.wolf`.

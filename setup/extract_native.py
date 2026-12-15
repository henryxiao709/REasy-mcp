"""Extract REasy's native extension modules from an installed REasy.exe (read-only).

The REasy source tree ships only fast_pakresolve and fastmesh as prebuilt .pyd
files; the other native modules (fastgraph, ...) live inside the PyInstaller
one-file build of the installed REasy.exe. This script copies those modules out
of that bundle into reasy-mcp/native so the headless host can import them. The
REasy installation itself is only read; the extracted modules are not part of
this repository.

Usage:
    python setup/extract_native.py --exe PATH          # extract into reasy-mcp/native
    python setup/extract_native.py --exe PATH --list   # list native entries, extract nothing
    python setup/extract_native.py --exe PATH --out DIR
The --exe default is the REASY_MCP_REASY_EXE environment variable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "native"


def default_exe() -> Path | None:
    value = os.environ.get("REASY_MCP_REASY_EXE", "").strip()
    return Path(value) if value else None
MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE = struct.Struct("!8sIIII64s")  # magic, package length, TOC offset, TOC length, python version, python library
ENTRY = struct.Struct("!IIIIBB")  # entry length, data offset, data length, unpacked length, compressed flag, type code
PREFIXES = ("fast", "libgdeflate", "msvcp140", "vcruntime140", "dxcompiler")


def read_archive(exe: Path):
    data = exe.read_bytes()
    offset = data.rfind(MAGIC)
    if offset < 0:
        raise SystemExit(f"PyInstaller cookie not found in {exe}")
    _magic, package_length, toc_offset, toc_length, python_version, python_library = COOKIE.unpack_from(data, offset)
    cookie_end = offset + COOKIE.size
    package_start = cookie_end - package_length
    toc_start = package_start + toc_offset
    if not (0 <= package_start and toc_start >= package_start and toc_start + toc_length <= cookie_end):
        raise SystemExit("unexpected PyInstaller layout")
    rows = []
    position = toc_start
    while position < toc_start + toc_length:
        entry_length, data_offset, data_length, unpacked_length, compressed, type_code = ENTRY.unpack_from(data, position)
        if entry_length < ENTRY.size or position + entry_length > toc_start + toc_length:
            raise SystemExit("invalid TOC entry")
        name = data[position + ENTRY.size: position + entry_length].split(b"\0", 1)[0].decode("utf-8", "replace")
        rows.append((name, chr(type_code), data_offset, data_length, unpacked_length, compressed))
        position += entry_length
    return data, package_start, python_version, python_library.rstrip(b"\0").decode("ascii", "replace"), rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract REasy native modules from REasy.exe")
    parser.add_argument("--exe", type=Path, default=default_exe(),
                        help="installed REasy.exe (default: REASY_MCP_REASY_EXE)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--list", action="store_true", help="list native entries and exit")
    args = parser.parse_args(argv)
    if args.exe is None:
        raise SystemExit("no REasy.exe given: pass --exe PATH or set REASY_MCP_REASY_EXE")
    if not args.exe.is_file():
        raise SystemExit(f"REasy.exe not found: {args.exe}")
    data, package_start, python_version, python_library, rows = read_archive(args.exe)
    native = [row for row in rows if row[0].lower().endswith((".pyd", ".dll"))]
    selected = [row for row in native if os.path.basename(row[0]).lower().startswith(PREFIXES)]
    if args.list:
        for row in native:
            print(f"{row[0]}\t{row[1]}\tstored={row[3]}\tsize={row[4]}")
        print(f"{len(native)} native entries; {len(selected)} selected by prefix {PREFIXES}")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    extracted = []
    for name, _type_code, data_offset, data_length, unpacked_length, compressed in selected:
        blob = data[package_start + data_offset: package_start + data_offset + data_length]
        if compressed:
            blob = zlib.decompress(blob)
        target = args.out / os.path.basename(name)
        target.write_bytes(blob)
        extracted.append(
            {
                "entry": name,
                "file": target.name,
                "size": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest(),
                "size_matches": len(blob) == unpacked_length,
            }
        )
    provenance = {
        "source_exe": str(args.exe),
        "source_exe_size": args.exe.stat().st_size,
        "source_exe_sha256": hashlib.sha256(data).hexdigest(),
        "python_version": python_version,
        "python_library": python_library,
        "selected_prefixes": list(PREFIXES),
        "extracted": extracted,
    }
    (args.out / "SOURCE.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    mismatched = [item["file"] for item in extracted if not item["size_matches"]]
    print(f"extracted {len(extracted)} modules into {args.out}")
    print(f"python {python_version} ({python_library}); size mismatches: {mismatched or 'none'}")
    for item in extracted:
        print(f"  {item['file']}  {item['size']}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

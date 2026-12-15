"""Fail when the working tree contains machine-local or personal data.

Usage:
    python tools/privacy_scan.py [--root DIR] [--term WORD ...]

Checks every text file for drive-letter paths, home paths, e-mail addresses,
IPv4 addresses, GitHub and API tokens, and the current OS user name. Extra
words given with --term are matched as case-sensitive substrings. Exit code 0
means no hit.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import sys

SKIP_DIRS = {".git", "__pycache__", "native", "runtime", "tmp", ".venv", "venv"}
TEXT_SUFFIXES = {"", ".cfg", ".ini", ".json", ".md", ".py", ".toml", ".txt", ".yaml", ".yml"}

PATTERNS = [
    ("drive path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")),
    ("home path", re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+")),
    ("e-mail", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("ipv4", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    ("github token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("api key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("bearer token", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--term", action="append", default=[], metavar="WORD")
    args = parser.parse_args(argv)

    extra = [(f"term {word!r}", re.compile(re.escape(word))) for word in args.term]
    user = getpass.getuser()
    if len(user) >= 3:
        extra.append(("os user name", re.compile(re.escape(user))))

    hits: list[tuple[str, int, str, str]] = []
    scanned = 0
    for directory, subdirs, files in os.walk(args.root):
        subdirs[:] = sorted(name for name in subdirs if name not in SKIP_DIRS)
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() not in TEXT_SUFFIXES:
                continue
            path = os.path.join(directory, name)
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    lines = handle.read().split("\n")
            except OSError:
                continue
            scanned += 1
            for number, line in enumerate(lines, 1):
                for label, pattern in PATTERNS + extra:
                    match = pattern.search(line)
                    if match:
                        start = max(0, match.start() - 20)
                        hits.append((os.path.relpath(path, args.root), number, label,
                                     line[start:match.end() + 20].strip()))

    print(f"scanned {scanned} files; hits: {len(hits)}")
    for rel, number, label, snippet in hits[:50]:
        print(f"  {rel}:{number}: {label}: {snippet[:90]}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

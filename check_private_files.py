#!/usr/bin/env python3
import argparse
import itertools
import sys
from pathlib import Path, PurePosixPath

from repository_files import listed_files

PRIVATE_NAMES = {"claude.md", "claude.local.md", ".claude"}
PRIVATE_DIRECTORY = ("docs", "architecture")


def is_private(name: str) -> bool:
    parts = PurePosixPath(name.lower()).parts
    in_private_directory = PRIVATE_DIRECTORY in itertools.pairwise(parts)
    return in_private_directory or not PRIVATE_NAMES.isdisjoint(parts)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fail when a public repository tracks agent files."
    )
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    found = [
        name for name in listed_files(parser.parse_args().root, "--cached") if is_private(name)
    ]
    for name in found:
        sys.stdout.write(f"{name}: must not be tracked in a public repository\n")
    sys.stderr.write(f"private-files: {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

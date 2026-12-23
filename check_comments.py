#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from no_comments.registry import scan_file
from repository_files import listed_files

MINIMUM_PYTHON = (3, 12)


def check(root: Path, *, javascript_by_eslint: bool) -> list[str]:
    names = listed_files(root, "--cached", "--others", "--exclude-standard")
    return [
        f"{name}:{finding.line}: {finding.reason}"
        for name in names
        if (root / name).is_file() and not (root / name).is_symlink()
        for finding in scan_file(
            Path(name), (root / name).read_bytes(), javascript_by_eslint=javascript_by_eslint
        )
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail on any comment in a repository.")
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    parser.add_argument(
        "--javascript-by-eslint",
        action="store_true",
        help="the repository checks JavaScript and TypeScript with its own ESLint rule",
    )
    arguments = parser.parse_args()
    if sys.version_info < MINIMUM_PYTHON:
        sys.exit("no-comments needs Python 3.12 or later")
    found = check(arguments.root, javascript_by_eslint=arguments.javascript_by_eslint)
    for line in found:
        sys.stdout.write(f"{line}\n")
    sys.stderr.write(f"no-comments: {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from no_comments.pins import is_workflow_or_action
from repository_files import listed_files
from workflow_policy.rules import workflow_findings


def check(root: Path, *, is_public: bool) -> list[str]:
    names = listed_files(root, "--cached", "--others", "--exclude-standard")
    return [
        f"{name}: {finding}"
        for name in names
        if is_workflow_or_action(Path(name)) and (root / name).is_file()
        for finding in workflow_findings((root / name).read_text(), is_public=is_public)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail on workflows that break the CI policy.")
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    parser.add_argument(
        "--public",
        action="store_true",
        help="the repository is public, so it may use no secret but GITHUB_TOKEN",
    )
    arguments = parser.parse_args()
    found = check(arguments.root, is_public=arguments.public)
    for line in found:
        sys.stdout.write(f"{line}\n")
    sys.stderr.write(f"workflow-policy: {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

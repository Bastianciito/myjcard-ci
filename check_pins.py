#!/usr/bin/env python3
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import yaml

from no_comments.pins import ACTION_PIN, HOOK_PIN, pin_pattern
from repository_files import listed_files
from workflow_policy.document import load

GITHUB_REPOSITORY = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?")
TIMEOUT_SECONDS = 60


class Pin(NamedTuple):
    file: str
    line: int
    repository: str
    revision: str
    version: str


class PinError(Exception):
    pass


def declared_pins(root: Path) -> list[Pin]:
    names = listed_files(root, "--cached", "--others", "--exclude-standard")
    pins = []
    for name in names:
        pattern = pin_pattern(Path(name))
        if pattern is None or not (root / name).is_file():
            continue
        text = (root / name).read_text()
        repositories = hook_repositories(name, text) if pattern is HOOK_PIN else {}
        for number, line in enumerate(text.splitlines(), start=1):
            match = pattern.fullmatch(line)
            if match is None:
                continue
            revision, version = match["revision"], match["version"]
            owners = [match["repository"]] if pattern is ACTION_PIN else repositories.get(revision)
            if not owners:
                raise PinError(f"{name}:{number}: the pin belongs to no GitHub repository")
            pins += [Pin(name, number, owner, revision, version) for owner in owners]
    return pins


def hook_repositories(name: str, text: str) -> dict[str, list[str]]:
    try:
        entries = load(text).get("repos")
    except yaml.YAMLError as error:
        raise PinError(f"{name}: cannot be parsed: {error}") from error
    found: dict[str, list[str]] = {}
    for entry in entries if isinstance(entries, list) else []:
        match = GITHUB_REPOSITORY.fullmatch(str(entry.get("repo")))
        if match:
            found.setdefault(str(entry.get("rev")), []).append(match[1])
    return found


def tagged_revision(repository: str, version: str) -> str | None:
    tag = f"refs/tags/{version}"
    command = ["git", "ls-remote", f"https://github.com/{repository}", tag, f"{tag}^{{}}"]
    environment = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    try:
        listing = subprocess.run(  # noqa: S603
            command, check=True, capture_output=True, env=environment, timeout=TIMEOUT_SECONDS
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise PinError(
            f"cannot read the tags of {repository}: is the network available?"
        ) from error
    lines = (line.split("\t", 1) for line in listing.stdout.decode().splitlines())
    revisions = {name: revision for revision, name in lines}
    return revisions.get(f"{tag}^{{}}", revisions.get(tag))


def wrong_pins(pins: list[Pin]) -> list[str]:
    tagged = {
        key: tagged_revision(*key)
        for key in sorted({(pin.repository, pin.version) for pin in pins})
    }
    return [
        f"{pin.file}:{pin.line}: {pin.version} of {pin.repository} is "
        f"{tagged[pin.repository, pin.version] or 'not a tag'}, not {pin.revision}"
        for pin in pins
        if tagged[pin.repository, pin.version] != pin.revision
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check that every pin is the version it names.")
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    arguments = parser.parse_args()
    try:
        pins = declared_pins(arguments.root)
        found = wrong_pins(pins)
    except PinError as error:
        sys.stderr.write(f"pins: {error}\n")
        return 2
    for line in found:
        sys.stdout.write(f"{line}\n")
    sys.stderr.write(f"pins: {len(pins)} checked, {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
import argparse
import re
import sys
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path, PurePath
from typing import Any

import yaml

from repository_files import listed_files
from workflow_policy.document import load

CONFIGURATION = ".github/dependabot.yml"
MINIMUM_DAYS = 7
COOLDOWN_DAYS = {"default-days", "semver-major-days", "semver-minor-days", "semver-patch-days"}
OPTIONS = {
    "assignees",
    "commit-message",
    "cooldown",
    "directories",
    "directory",
    "groups",
    "ignore",
    "labels",
    "milestone",
    "open-pull-requests-limit",
    "package-ecosystem",
    "pull-request-branch-name",
    "rebase-strategy",
    "schedule",
    "versioning-strategy",
}
IMAGE_ECOSYSTEMS = {"docker", "docker-compose"}
RELEASED_ECOSYSTEMS = {"docker", "npm", "pip", "uv"}
RELEASE_PREFIXES = {"deps", "fix"}
MAJOR = ["version-update:semver-major"]
POSTGRES = re.compile(
    r"^\s*(?:FROM\s+(?:--\S+\s+)*|(?:-\s+)?image:\s*[\"']?)(?:[\w.-]+(?::\d+)?/)*postgres(?:[:@\s\"']|$)",
    re.IGNORECASE | re.MULTILINE,
)


def uses_postgres(root: Path, names: list[str]) -> bool:
    return any(
        POSTGRES.search((root / name).read_text())
        for name in names
        if ("dockerfile" in PurePath(name).name.lower() or name.endswith((".yml", ".yaml")))
        and (root / name).is_file()
    )


def cooldown_findings(cooldown: object) -> Iterator[str]:
    if not isinstance(cooldown, dict) or "default-days" not in cooldown:
        yield f"needs a cooldown with default-days of at least {MINIMUM_DAYS}"
        return
    for name, days in cooldown.items():
        if name not in COOLDOWN_DAYS:
            yield f"cooldown.{name} is not allowed: every dependency waits"
        elif type(days) is not int or days < MINIMUM_DAYS:
            yield f"cooldown.{name} must be at least {MINIMUM_DAYS}"


def ignore_findings(entry: dict[Any, Any], *, has_postgres: bool) -> Iterator[str]:
    ignored = entry.get("ignore", [])
    if not isinstance(ignored, list) or not all(isinstance(item, dict) for item in ignored):
        yield "ignore must be a list of dependencies"
        return
    for item in ignored:
        if item.keys() != {"dependency-name", "update-types"} or item["update-types"] != MAJOR:
            yield f"ignore may only name a dependency and {MAJOR}, which keeps security updates"
            return
    is_image = entry.get("package-ecosystem") in IMAGE_ECOSYSTEMS
    names = [str(item["dependency-name"]) for item in ignored]
    if has_postgres and is_image and not any(fnmatchcase("postgres", name) for name in names):
        yield "must ignore the major versions of postgres"


def entry_findings(entry: dict[Any, Any], *, has_postgres: bool) -> Iterator[str]:
    for option in sorted(str(key) for key in entry.keys() - OPTIONS):
        yield f"{option} is not allowed"
    yield from cooldown_findings(entry.get("cooldown"))
    yield from ignore_findings(entry, has_postgres=has_postgres)
    limit = entry.get("open-pull-requests-limit", 1)
    if type(limit) is not int or limit < 1:
        yield "open-pull-requests-limit must not turn the updates off"
    message = entry.get("commit-message")
    prefix = message.get("prefix") if isinstance(message, dict) else None
    if not isinstance(prefix, str) or not re.fullmatch(r"[a-z]+", prefix):
        yield "commit-message.prefix must be a commit type"
    elif entry.get("package-ecosystem") in RELEASED_ECOSYSTEMS and prefix not in RELEASE_PREFIXES:
        yield "commit-message.prefix must be fix or deps, which cause a release"


def dependabot_findings(text: str, *, has_postgres: bool) -> list[str]:
    try:
        document = load(text)
    except yaml.YAMLError as error:
        return [f"cannot be parsed: {error}"]
    entries = document.get("updates")
    if document.keys() != {"version", "updates"} or document["version"] != 2:
        return ["must hold only version 2 and updates"]
    if (
        not isinstance(entries, list)
        or not entries
        or not all(isinstance(entry, dict) for entry in entries)
    ):
        return ["updates must be a list of entries"]
    found = [
        f"{entry.get('package-ecosystem')}: {finding}"
        for entry in entries
        for finding in entry_findings(entry, has_postgres=has_postgres)
    ]
    if has_postgres and not any(
        entry.get("package-ecosystem") in IMAGE_ECOSYSTEMS for entry in entries
    ):
        found.append("the postgres image is not updated")
    return found


def check(root: Path) -> list[str]:
    names = listed_files(root, "--cached", "--others", "--exclude-standard")
    if CONFIGURATION not in names or not (root / CONFIGURATION).is_file():
        return [f"{CONFIGURATION}: is missing"]
    text = (root / CONFIGURATION).read_text()
    has_postgres = uses_postgres(root, names)
    return [
        f"{CONFIGURATION}: {finding}"
        for finding in dependabot_findings(text, has_postgres=has_postgres)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail when Dependabot does not follow the policy.")
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    found = check(parser.parse_args().root)
    for line in found:
        sys.stdout.write(f"{line}\n")
    sys.stderr.write(f"dependabot-policy: {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

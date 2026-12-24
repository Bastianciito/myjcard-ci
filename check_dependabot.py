#!/usr/bin/env python3
import argparse
import re
import sys
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path, PurePath
from typing import Any, NamedTuple

import yaml

from image_references import UnreadableError, declared, image_files, is_dockerfile, read_image
from repository_files import listed_files
from workflow_policy.document import load

CONFIGURATION = ".github/dependabot.yml"
OTHER_NAME = ".github/dependabot.yaml"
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
ECOSYSTEMS = {
    "docker",
    "docker-compose",
    "github-actions",
    "npm",
    "pip",
    "pre-commit",
    "terraform",
    "uv",
}
ECOSYSTEM_OF = {
    ".pre-commit-config.yaml": "pre-commit",
    ".terraform.lock.hcl": "terraform",
    "pnpm-lock.yaml": "npm",
    "uv.lock": "uv",
}
IMAGE_ECOSYSTEMS = {"docker", "docker-compose"}
RELEASED_ECOSYSTEMS = {"docker", "npm", "pip", "uv"}
DIRECTORY = re.compile(r"/|(?:/(?!\.\.?(?:/|$))[^/]+)+/?")
RELEASE_PREFIXES = {"deps", "fix"}
INTERVALS = {"daily", "weekly"}
MAJOR = ["version-update:semver-major"]


class Usage(NamedTuple):
    ecosystems: set[tuple[str, str]]
    postgres: set[str]


def usage(root: Path) -> Usage:
    ecosystems = set()
    for name in listed_files(root, "--cached", "--others", "--exclude-standard"):
        path = PurePath(name)
        if path.name in ECOSYSTEM_OF:
            ecosystems.add((ECOSYSTEM_OF[path.name], path.parent.as_posix()))
        elif name.startswith(".github/workflows/"):
            ecosystems.add(("github-actions", "."))
    postgres = set()
    for name, text in image_files(root):
        images = [read_image(reference.text) for reference in declared(name, text)]
        paths = {image.path for image in images if image}
        postgres |= {path for path in paths if PurePath(path).name == "postgres"}
        if is_dockerfile(name) and (len(paths) < len(images) or paths - {"scratch"}):
            ecosystems.add(("docker", PurePath(name).parent.as_posix()))
    return Usage(ecosystems, postgres)


def cooldown_findings(cooldown: object) -> Iterator[str]:
    if not isinstance(cooldown, dict) or "default-days" not in cooldown:
        yield f"needs a cooldown with default-days of at least {MINIMUM_DAYS}"
        return
    for name, days in cooldown.items():
        if name not in COOLDOWN_DAYS:
            yield f"cooldown.{name} is not allowed: every dependency waits"
        elif type(days) is not int or days < MINIMUM_DAYS:
            yield f"cooldown.{name} must be at least {MINIMUM_DAYS}"


def directories(entry: dict[Any, Any], root: Path) -> set[str]:
    single = entry.get("directory")
    patterns = entry.get("directories") if single is None else [single]
    if not isinstance(patterns, list):
        return set()
    found = set()
    for pattern in map(str, patterns):
        if not DIRECTORY.fullmatch(pattern) or (single is not None and "*" in pattern):
            return set()
        relative = pattern.strip("/")
        paths = [path for path in (root.glob(relative) if relative else [root]) if path.is_dir()]
        if not paths:
            return set()
        found |= {path.relative_to(root).as_posix() for path in paths}
    return found


def ignore_findings(entry: dict[Any, Any], postgres: set[str]) -> Iterator[str]:
    ignored = entry.get("ignore", [])
    if not isinstance(ignored, list) or not all(isinstance(item, dict) for item in ignored):
        yield "ignore must be a list of dependencies"
        return
    for item in ignored:
        if item.keys() != {"dependency-name", "update-types"} or item["update-types"] != MAJOR:
            yield f"ignore may only name a dependency and {MAJOR}, which keeps security updates"
            return
    if str(entry.get("package-ecosystem")) not in IMAGE_ECOSYSTEMS:
        return
    names = [str(item["dependency-name"]) for item in ignored]
    for image in sorted(postgres):
        if not any(fnmatchcase(image, name) for name in names):
            yield f"must ignore the major versions of {image}"


def entry_findings(entry: dict[Any, Any], root: Path, postgres: set[str]) -> Iterator[str]:
    ecosystem = str(entry.get("package-ecosystem"))
    if ecosystem not in ECOSYSTEMS:
        yield f"package-ecosystem must be one of {', '.join(sorted(ECOSYSTEMS))}"
    if not directories(entry, root):
        yield "directory must name directories of the repository"
    schedule = entry.get("schedule")
    if not isinstance(schedule, dict) or str(schedule.get("interval")) not in INTERVALS:
        yield "schedule.interval must be weekly or daily"
    for option in sorted(str(key) for key in entry.keys() - OPTIONS):
        yield f"{option} is not allowed"
    yield from cooldown_findings(entry.get("cooldown"))
    yield from ignore_findings(entry, postgres)
    limit = entry.get("open-pull-requests-limit", 1)
    if type(limit) is not int or limit < 1:
        yield "open-pull-requests-limit must not turn the updates off"
    message = entry.get("commit-message")
    prefix = message.get("prefix") if isinstance(message, dict) else None
    if not isinstance(prefix, str) or not re.fullmatch(r"[a-z]+", prefix):
        yield "commit-message.prefix must be a commit type"
    elif ecosystem in RELEASED_ECOSYSTEMS and prefix not in RELEASE_PREFIXES:
        yield "commit-message.prefix must be fix or deps, which cause a release"


def dependabot_findings(text: str, root: Path, used: Usage) -> list[str]:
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
        for finding in entry_findings(entry, root, used.postgres)
    ]
    updated = {
        (str(entry.get("package-ecosystem")), directory)
        for entry in entries
        for directory in directories(entry, root)
    }
    found += [
        f"{ecosystem}: needs an entry for the directory /{directory.removeprefix('.')}"
        for ecosystem, directory in sorted(used.ecosystems - updated)
    ]
    if used.postgres and not IMAGE_ECOSYSTEMS & {ecosystem for ecosystem, _ in updated}:
        found.append("the postgres image is not updated")
    return found


def check(root: Path) -> list[str]:
    names = listed_files(root, "--cached", "--others", "--exclude-standard")
    found = [f"{OTHER_NAME}: must be named dependabot.yml"] if OTHER_NAME in names else []
    if CONFIGURATION not in names or not (root / CONFIGURATION).is_file():
        return [*found, f"{CONFIGURATION}: is missing"]
    try:
        used = usage(root)
    except UnreadableError as error:
        return [*found, str(error)]
    text = (root / CONFIGURATION).read_text()
    return found + [
        f"{CONFIGURATION}: {finding}" for finding in dependabot_findings(text, root, used)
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

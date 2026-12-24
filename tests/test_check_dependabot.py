import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from check_dependabot import CONFIGURATION, check, dependabot_findings
from tests.support import repository

IGNORED: dict[str, Any] = {
    "dependency-name": "postgres",
    "update-types": ["version-update:semver-major"],
}


def entry(ecosystem: str = "docker", **options: Any) -> dict[str, Any]:
    return {
        "package-ecosystem": ecosystem,
        "directory": "/",
        "schedule": {"interval": "weekly"},
        "cooldown": {"default-days": 7},
        "commit-message": {"prefix": "fix"},
        **options,
    }


def findings(*entries: dict[str, Any], has_postgres: bool = False) -> list[str]:
    text = yaml.safe_dump({"version": 2, "updates": copy.deepcopy(list(entries))})
    return dependabot_findings(text, has_postgres=has_postgres)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"cooldown": {"default-days": 14, "semver-major-days": 30}},
        {"commit-message": {"prefix": "deps", "prefix-development": "chore", "include": "scope"}},
        {"ignore": [IGNORED | {"dependency-name": "node"}]},
        {"groups": {"all": {"patterns": ["*"]}}, "open-pull-requests-limit": 10},
    ],
)
def test_wp007_a_configuration_that_follows_the_policy_passes(options: dict[str, Any]) -> None:
    assert findings(entry(**options), entry("github-actions")) == []


@pytest.mark.parametrize(
    "options",
    [
        {"cooldown": None},
        {"cooldown": {}},
        {"cooldown": {"default-days": 6}},
        {"cooldown": {"default-days": True}},
        {"cooldown": {"default-days": "7"}},
        {"cooldown": {"semver-major-days": 7}},
        {"cooldown": {"default-days": 7, "semver-patch-days": 0}},
        {"cooldown": {"default-days": 7, "exclude": ["a"]}},
        {"cooldown": {"default-days": 7, "include": ["a"]}},
        {"cooldown": {"default-days": 7, "other-days": 7}},
        {"ignore": [{"dependency-name": "a"}]},
        {"ignore": [{"dependency-name": "a", "versions": ["> 1"]}]},
        {"ignore": [IGNORED | {"update-types": ["version-update:semver-patch"]}]},
        {"ignore": "a"},
        {"open-pull-requests-limit": 0},
        {"commit-message": {"prefix": "chore"}},
        {"commit-message": {"prefix": "Bump things"}},
        {"commit-message": None},
        {"allow": [{"dependency-name": "a"}]},
        {"registries": "*"},
        {"target-branch": "next"},
        {"exclude-paths": ["a"]},
        {"insecure-external-code-execution": "allow"},
    ],
)
def test_wp007_a_configuration_that_weakens_the_policy_fails(options: dict[str, Any]) -> None:
    found = findings(entry("github-actions"), entry(**options))
    assert len(found) == 1
    assert found[0].startswith("docker: ")


@pytest.mark.parametrize(
    "text",
    [
        "updates: []",
        "version: 2\nupdates: []",
        "version: 2\nupdates: [a]",
        "version: 1\nupdates: [{}]",
        "version: 2\nregistries: {}\nupdates: [{}]",
        "version: 2\nupdates: [{cooldown: {default-days: 7, default-days: 0}}]",
        "version: 2\nupdates:\n  - &a {}\n  - *a",
        "[]",
    ],
)
def test_wp007_a_configuration_that_cannot_be_read_fails(text: str) -> None:
    assert len(dependabot_findings(text, has_postgres=False)) == 1


@pytest.mark.parametrize(
    ("name", "text", "uses_postgres"),
    [
        ("image/Dockerfile", "FROM postgres:18@sha256:0\n", True),
        ("Dockerfile", "FROM --platform=linux/amd64 docker.io/library/postgres:18 AS a\n", True),
        ("compose.yaml", "services:\n  a:\n    image: postgres:18\n", True),
        ("compose.yaml", "services:\n  a:\n    image: postgres-exporter:1\n", False),
        ("a.py", 'URL = "a@postgres:5432"\n', False),
    ],
)
def test_wp007_major_versions_of_postgres_are_ignored_where_it_is_used(
    tmp_path: Path,
    name: str,
    text: str,
    uses_postgres: bool,  # noqa: FBT001
) -> None:
    without: dict[str, Any] = {}
    cases = [(without, not uses_postgres), ({"ignore": [IGNORED]}, True)]
    for number, (options, passes) in enumerate(cases):
        configuration = yaml.safe_dump({"version": 2, "updates": [entry(**options)]})
        files = {name: text, CONFIGURATION: configuration}
        assert (check(repository(tmp_path / str(number), files)) == []) is passes
    assert (findings(entry("uv"), has_postgres=uses_postgres) == []) is not uses_postgres


def test_wp007_a_repository_without_a_configuration_fails(tmp_path: Path) -> None:
    files = {"a.txt": "", ".github/dependabot.yaml": "version: 2\n"}
    assert check(repository(tmp_path, files)) == [f"{CONFIGURATION}: is missing"]

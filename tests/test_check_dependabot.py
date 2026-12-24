import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from check_dependabot import CONFIGURATION, OTHER_NAME, Usage, check, dependabot_findings
from tests.support import ROOT, repository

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


def configuration(*entries: dict[str, Any]) -> str:
    return yaml.safe_dump({"version": 2, "updates": copy.deepcopy(list(entries))})


def findings(*entries: dict[str, Any]) -> list[str]:
    return dependabot_findings(configuration(*entries), ROOT, Usage(set(), set()))


@pytest.fixture
def checked(tmp_path: Path) -> Any:
    def found(files: dict[str, str], *entries: dict[str, Any]) -> list[str]:
        directory = tmp_path / str(len(list(tmp_path.iterdir())))
        return check(repository(directory, files | {CONFIGURATION: configuration(*entries)}))

    return found


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"cooldown": {"default-days": 14, "semver-major-days": 30}},
        {"commit-message": {"prefix": "deps", "prefix-development": "chore", "include": "scope"}},
        {"ignore": [IGNORED | {"dependency-name": "node"}]},
        {"groups": {"all": {"patterns": ["*"]}}, "open-pull-requests-limit": 10},
        {"schedule": {"interval": "daily", "time": "05:00"}},
        {"directory": None, "directories": ["/", "/tests/fixtures/*-image"]},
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
        {"schedule": None},
        {"schedule": {}},
        {"schedule": {"interval": "yearly"}},
        {"schedule": {"interval": "cron", "cronjob": "0 0 29 2 *"}},
        {"directory": None},
        {"directory": "/missing"},
        {"directory": "/README.md"},
        {"directory": "/tests/../tests"},
        {"directory": "/test*"},
        {"directory": None, "directories": "/"},
        {"directory": None, "directories": []},
        {"directory": None, "directories": ["/", "/missing"]},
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
    assert len(dependabot_findings(text, ROOT, Usage(set(), set()))) == 1


@pytest.mark.parametrize("ecosystem", ["gitsubmodule", "dockerfile", "", ["docker"]])
def test_wp007_only_ecosystems_of_the_projects_are_updated(ecosystem: Any) -> None:
    found = findings(entry() | {"package-ecosystem": ecosystem})
    assert len(found) == 1
    assert "package-ecosystem must be one of" in found[0]


@pytest.mark.parametrize(
    ("name", "text", "image"),
    [
        ("Dockerfile", f"FROM postgres:18@sha256:{'0' * 64}\n", "postgres"),
        (
            "Dockerfile",
            "FROM --platform=a docker.io/library/postgres:18 AS a\n",
            "library/postgres",
        ),
        ("Containerfile", "FROM \\\n  bitnami/postgres:18\n", "bitnami/postgres"),
        ("compose.yaml", "services:\n  a:\n    image: postgres:18\n", "postgres"),
        ("compose.yaml", "services: {a: {image: 'localhost:5000/a/postgres:18'}}\n", "a/postgres"),
        ("compose.yaml", "services:\n  a:\n    image: postgres-exporter:1\n", None),
        ("Dockerfile", "FROM node:1 AS postgres\nFROM postgres\n", None),
        ("a.py", 'URL = "a@postgres:5432"\n', None),
    ],
)
def test_wp007_major_versions_of_postgres_are_ignored_by_the_name_that_dependabot_uses(
    checked: Any, name: str, text: str, image: str | None
) -> None:
    files = {name: text}
    other = IGNORED | {"dependency-name": "postgres-other"}
    for ignored in ([], [other]):
        expected = [f"{CONFIGURATION}: docker: must ignore the major versions of {image}"]
        assert checked(files, entry(ignore=ignored)) == (expected if image else [])
    if image:
        for pattern in (image, "*postgres"):
            ignored = [IGNORED | {"dependency-name": pattern}]
            assert checked(files, entry(ignore=ignored)) == []
        assert f"{CONFIGURATION}: the postgres image is not updated" in checked(files, entry("uv"))


@pytest.mark.parametrize(
    ("name", "ecosystem", "directory"),
    [
        ("image/Dockerfile", "docker", "/image"),
        ("Containerfile", "docker", "/"),
        ("a/uv.lock", "uv", "/a"),
        ("pnpm-lock.yaml", "npm", "/"),
        (".github/workflows/ci.yml", "github-actions", "/"),
        (".pre-commit-config.yaml", "pre-commit", "/"),
        ("terraform/a/.terraform.lock.hcl", "terraform", "/terraform/a"),
    ],
)
def test_wp007_every_ecosystem_in_use_needs_an_entry_for_its_directory(
    checked: Any, name: str, ecosystem: str, directory: str
) -> None:
    files = {name: "FROM a:1\n" if name.endswith("file") else "", "other/a.txt": ""}
    expected = [f"{CONFIGURATION}: {ecosystem}: needs an entry for the directory {directory}"]
    assert checked(files, entry("pip")) == expected
    assert checked(files, entry(ecosystem, directory="/other")) == expected
    assert checked(files, entry(ecosystem, directory=directory)) == []


def test_wp007_a_dockerfile_without_a_base_image_needs_no_entry(checked: Any) -> None:
    text = "FROM scratch AS a\nFROM a\nCOPY --from=0 /a /a\n"
    assert checked({"a/Dockerfile": text}, entry("pip")) == []
    assert len(checked({"a/Dockerfile": "FROM $BASE\n"}, entry("pip"))) == 1


def test_wp007_a_file_that_cannot_be_read_fails(checked: Any) -> None:
    found = checked({"a.yaml": "a: [\n"}, entry("pip"))
    assert len(found) == 1
    assert found[0].startswith("a.yaml: cannot be read")


def test_wp007_a_repository_without_a_configuration_fails(tmp_path: Path) -> None:
    assert check(repository(tmp_path, {"a.txt": ""})) == [f"{CONFIGURATION}: is missing"]


def test_wp007_the_other_name_of_the_configuration_is_refused(checked: Any) -> None:
    found = checked({OTHER_NAME: "version: 2\n"}, entry())
    assert found == [f"{OTHER_NAME}: must be named dependabot.yml"]

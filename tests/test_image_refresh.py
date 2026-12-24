import base64
import contextlib
import importlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests.support import ROOT

OLD = f"sha256:{'0' * 64}"
NEW = f"sha256:{'1' * 64}"
TOOL = f"sha256:{'2' * 64}"
DOCKERFILE = f"""\
FROM ghcr.io/a/tool:1@{TOOL} AS tool
FROM python:3.13-slim@{OLD} AS builder
RUN apt-get install build-only=1.0
FROM python:3.13-slim@{OLD} AS runtime
RUN apt-get install --yes ffmpeg \\
    libc6=2.41-12+deb13u5 \\
    login.defs=1:4.17.4-2 \\
    zlib1g=1.3
FROM runtime
ENV UV_NO_CACHE=1 mode=copy
"""
POLICY = """\
libc6:
  Installed: 2.41-12+deb13u5
  Candidate: 2.41-12+deb13u6
  Version table:
login.defs:
  Installed: (none)
  Candidate: 1:4.17.5-0+deb13u1
zlib1g:
  Installed: 1.3
  Candidate: 1.3
"""
PLAN = {
    "changes": [
        {"old": f"python:3.13-slim@{OLD}", "new": f"python:3.13-slim@{NEW}"},
        {"old": "libc6=2.41-12+deb13u5", "new": "libc6=2.41-12+deb13u6"},
        {"old": "login.defs=1:4.17.4-2", "new": "login.defs=1:4.17.5-0+deb13u1"},
    ],
    "created": "2026-12-19",
    "vulnerabilities": ["CVE-2026-1"],
}


def report(kind: str) -> str:
    found = {"Class": kind, "Vulnerabilities": [{"VulnerabilityID": "CVE-2026-1"}]}
    return json.dumps({"Results": [{"Class": "secret"}, found]})


@pytest.fixture
def images(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.syspath_prepend(str(ROOT / "images"))
    return monkeypatch


class Commands:
    def __init__(self, dockerfile: str, digest: str, branches: str = "") -> None:
        self.dockerfile, self.digest, self.branches = dockerfile, digest, branches
        self.seen: list[tuple[str, ...]] = []

    def __call__(self, *command: str) -> str:
        self.seen.append(command)
        if command[0] == "docker":
            return POLICY
        if command[0] == "gh":
            is_pulls = "/pulls?" in command[2]
            return (
                self.branches if is_pulls else base64.b64encode(self.dockerfile.encode()).decode()
            )
        return (
            f"{self.digest}\n" if command[1] == "digest" else '{"created": "2026-12-19T01:02:03Z"}'
        )


def plan(images: pytest.MonkeyPatch, directory: Path, commands: Commands, kind: str) -> int:
    module = importlib.import_module("plan_refresh")
    images.setattr(module, "run", commands)
    (directory / "report.json").write_text(report(kind))
    arguments = ["plan", str(directory / "report.json"), "a/b", "0" * 40, "./Dockerfile"]
    images.setattr("sys.argv", arguments)
    result: int = module.main()
    return result


def test_wp007_the_final_base_and_its_packages_are_updated(
    images: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = Commands(DOCKERFILE, NEW)
    assert plan(images, tmp_path, commands, "os-pkgs") == 0
    assert json.loads(capsys.readouterr().out) == PLAN
    docker = next(command for command in commands.seen if command[0] == "docker")
    assert f"python:3.13-slim@{NEW}" in docker
    assert docker[-3:] == ("libc6", "login.defs", "zlib1g")


@pytest.mark.parametrize(
    ("kind", "branches", "expected"),
    [
        ("os-pkgs", "", '"changes": []'),
        ("os-pkgs", "release-please--branches--main\n", ""),
        ("lang-pkgs", "", ""),
    ],
)
def test_wp007_a_rebuild_is_proposed_only_when_it_can_help(
    images: pytest.MonkeyPatch, tmp_path: Path, kind: str, branches: str, expected: str
) -> None:
    commands = Commands(f"FROM a:1@{OLD}\nRUN apt-get install ffmpeg\n", OLD, branches)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        assert plan(images, tmp_path, commands, kind) == 0
    assert expected in output.getvalue()
    assert bool(output.getvalue()) == bool(expected)


class GitHub:
    def __init__(self, *, has_branch: bool) -> None:
        self.has_branch = has_branch
        self.writes: dict[tuple[str, str], dict[str, Any]] = {}

    def __call__(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        name = path.removeprefix("repos/a/b/").split("?")[0]
        if method != "GET":
            assert body is not None
            self.writes[method, name] = body
            return {"sha": f"new-{name}", "html_url": "https://example.invalid/1"}
        return {
            "contents/Dockerfile": {"content": base64.b64encode(DOCKERFILE.encode()).decode()},
            f"git/commits/{'0' * 40}": {"tree": {"sha": "base-tree"}},
            "git/matching-refs/heads/image-refresh": [
                {"ref": "refs/heads/image-refresh-old"},
                *([{"ref": "refs/heads/image-refresh"}] if self.has_branch else []),
            ],
            "pulls": [{"number": 7}] if self.has_branch else [],
        }[name]


def propose(images: pytest.MonkeyPatch, github: GitHub, content: dict[str, Any]) -> int:
    module = importlib.import_module("propose_refresh")
    images.setattr(module, "api", github)
    images.setenv("PLAN", json.dumps(content))
    images.setattr("sys.argv", ["propose", "a/b", "0" * 40, "./Dockerfile"])
    result: int = module.main()
    return result


@pytest.mark.parametrize("has_branch", [False, True])
def test_wp007_the_patch_is_proposed_and_never_merged(
    images: pytest.MonkeyPatch,
    has_branch: bool,  # noqa: FBT001
) -> None:
    github = GitHub(has_branch=has_branch)
    assert propose(images, github, PLAN) == 0
    reference = ("PATCH", "git/refs/heads/image-refresh") if has_branch else ("POST", "git/refs")
    pull = ("PATCH", "pulls/7") if has_branch else ("POST", "pulls")
    assert list(github.writes) == [
        ("POST", "git/trees"),
        ("POST", "git/commits"),
        reference,
        pull,
    ]
    entry = github.writes["POST", "git/trees"]["tree"][0]
    assert entry["path"] == "Dockerfile"
    assert entry["content"].count(f"python:3.13-slim@{NEW}") == 2
    assert OLD not in entry["content"]
    assert f"ghcr.io/a/tool:1@{TOOL}" in entry["content"]
    assert (
        "    libc6=2.41-12+deb13u6 \\\n    login.defs=1:4.17.5-0+deb13u1 \\\n" in entry["content"]
    )
    commit = github.writes["POST", "git/commits"]
    assert commit["message"].startswith("fix(image): ")
    assert commit["parents"] == ["0" * 40]
    assert "CVE-2026-1" in github.writes[pull]["body"]


@pytest.mark.parametrize(
    "content",
    [
        {"changes": [{"old": f"python:3.13-slim@{OLD}", "new": f"evil:1@{NEW}"}]},
        {"changes": [{"old": f"python:3.13-slim@{OLD}", "new": "python:3.13-slim"}]},
        {"changes": [{"old": "libc6=2.41-12+deb13u5", "new": "other=1"}]},
        {"changes": [{"old": "libc6=2.41-12+deb13u5", "new": "libc6=1;curl"}]},
        {"changes": [{"old": "RUN", "new": "RUN curl"}]},
        {"changes": [{"old": "absent=1", "new": "absent=2"}]},
        {"vulnerabilities": ["@someone"]},
        {"created": "today @someone"},
    ],
)
def test_wp007_a_plan_that_changes_anything_else_is_refused(
    images: pytest.MonkeyPatch, content: dict[str, Any]
) -> None:
    github = GitHub(has_branch=False)
    assert propose(images, github, PLAN | content) == 1
    assert github.writes == {}

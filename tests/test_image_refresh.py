import base64
import importlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from tests.support import ROOT

OLD = f"sha256:{'0' * 64}"
NEW = f"sha256:{'1' * 64}"
TOOL = f"sha256:{'2' * 64}"
MAIN = "0" * 40
BUILT = "2026-12-19T01:02:03Z"
RELEASE = "release-please--branches--main\n"
DOCKERFILE = f"""\
FROM ghcr.io/a/tool:1@{TOOL} AS tool
FROM python:3.13-slim@{OLD} AS builder
RUN apt-get install build-only=1.0
FROM python:3.13-slim@{OLD} AS runtime
RUN apt-get install --yes ffmpeg \\
    libc6=5 \\
    zlib1g=5
FROM runtime
ENV UV_NO_CACHE=1 libc6=5
"""
UNPINNED = f"FROM python:3.13-slim@{OLD}\nRUN apt-get install ffmpeg\n"
BASE_CHANGE = {"old": f"python:3.13-slim@{OLD}", "new": f"python:3.13-slim@{NEW}"}
PACKAGE_CHANGE = {"old": "libc6=5", "new": "libc6=7"}
PLAN = {
    "changes": [BASE_CHANGE, PACKAGE_CHANGE],
    "created": "2026-12-19",
    "fixed": ["CVE-2026-1 in openssl"],
    "remaining": ["CVE-2026-1 in zlib1g"],
}


class Image(NamedTuple):
    installed: dict[str, int]
    candidates: dict[str, int]


SAME = Image({"libc6": 5, "openssl": 5, "zlib1g": 5}, {"libc6": 5, "openssl": 5, "zlib1g": 5})
PATCHED = Image({"libc6": 7, "openssl": 7, "zlib1g": 5}, {"libc6": 7, "openssl": 7, "zlib1g": 5})
ARCHIVE = Image(SAME.installed, PATCHED.candidates)


def report(*packages: str, kind: str = "os-pkgs", fixed: str = "6") -> dict[str, Any]:
    found = [
        {
            "PkgName": package,
            "VulnerabilityID": f"CVE-2026-{number}",
            "InstalledVersion": "5",
            "FixedVersion": fixed,
        }
        for number, package in enumerate(packages, start=1)
    ]
    return {"Results": [{"Class": "secret"}, {"Class": kind, "Vulnerabilities": found}]}


@pytest.fixture
def images(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.syspath_prepend(str(ROOT / "images"))
    return monkeypatch


class Registry:
    def __init__(
        self, dockerfile: str = DOCKERFILE, current: Image = SAME, newest: Image | None = None
    ) -> None:
        self.dockerfile = dockerfile
        self.bases = {OLD: current} | ({NEW: newest} if newest else {})
        self.created, self.branches = BUILT, ""

    def __call__(self, *command: str) -> str:
        if command[0] == "docker":
            script = command.index("-c")
            _, digest = command[script - 1].split("@")
            return self.versions(self.bases[digest], command[script + 3 :])
        if command[0] == "crane":
            answers = {
                "digest": f"{list(self.bases)[-1]}\n",
                "config": json.dumps({"created": self.created}),
            }
            return answers[command[1]]
        if "/pulls?" in command[2]:
            return self.branches
        return base64.b64encode(self.dockerfile.encode()).decode()

    @staticmethod
    def versions(image: Image, arguments: tuple[str, ...]) -> str:
        lines = ""
        for name, pin, fixed in zip(*[iter(arguments)] * 3, strict=True):
            candidate = image.candidates.get(name, 0)
            answers = [
                pin != "-" and candidate > int(pin),
                fixed != "-" and image.installed.get(name, 0) >= int(fixed),
                fixed != "-" and candidate >= int(fixed),
                "-" not in {pin, fixed} and int(pin) >= int(fixed),
            ]
            words = "|".join("yes" if answer else "no" for answer in answers)
            lines += f"{name}|{fixed}|{candidate or ''}|{words}\n"
        return lines


class Planned(NamedTuple):
    code: int
    plan: dict[str, Any] | None
    summary: str


@pytest.fixture
def plan(images: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Any:
    def planned(registry: Registry, content: dict[str, Any]) -> Planned:
        module = importlib.import_module("plan_refresh")
        images.setattr(module, "run", registry)
        file, summary = tmp_path / "report.json", tmp_path / "summary.md"
        file.write_text(json.dumps(content))
        summary.write_text("")
        images.setattr("sys.argv", ["plan", str(file), "a/b", MAIN, "./Dockerfile", str(summary)])
        code = module.main()
        output = capsys.readouterr().out
        return Planned(code, json.loads(output) if output else None, summary.read_text())

    return planned


def test_wp007_a_newer_base_and_newer_pins_are_proposed_when_they_fix_the_image(plan: Any) -> None:
    result = plan(Registry(newest=PATCHED), report("openssl", "libc6", "zlib1g"))
    assert result.plan == {
        "changes": [BASE_CHANGE, PACKAGE_CHANGE],
        "created": "2026-12-19",
        "fixed": ["CVE-2026-1 in openssl", "CVE-2026-2 in libc6"],
        "remaining": ["CVE-2026-3 in zlib1g"],
    }
    assert "the pin `zlib1g=5` has no fixed version to move to" in result.summary


def test_wp007_a_vulnerable_package_of_an_unchanged_base_opens_no_pull_request(plan: Any) -> None:
    code, content, summary = plan(Registry(UNPINNED, ARCHIVE), report("openssl"))
    assert (code, content) == (0, None)
    assert "| `openssl` | CVE-2026-1 | `5` | `6` | pin `openssl=7` where" in summary
    assert "No change of the base digest or of a pinned version fixes a system package" in summary
    assert "Merge" not in summary


def test_wp007_an_open_release_is_named_only_when_main_already_has_the_fix(plan: Any) -> None:
    registry = Registry(UNPINNED, ARCHIVE)
    registry.branches = RELEASE
    assert "release pull request" not in plan(registry, report("openssl")).summary
    registry = Registry(UNPINNED, PATCHED)
    registry.branches = RELEASE
    code, content, summary = plan(registry, report("openssl"))
    assert (code, content) == (0, None)
    assert "Merge the open release pull request to ship what is already fixed" in summary
    pinned = Registry(DOCKERFILE.replace("libc6=5", "libc6=7"), PATCHED)
    assert "Publish a release to ship" in plan(pinned, report("libc6")).summary


def test_wp007_a_pin_that_already_has_the_fix_only_needs_a_release(plan: Any) -> None:
    registry = Registry(DOCKERFILE.replace("libc6=5", "libc6=6"), PATCHED)
    code, content, summary = plan(registry, report("libc6"))
    assert (code, content) == (0, None)
    assert "Publish a release to ship" in summary


def test_wp007_an_open_release_does_not_hide_a_change_that_fixes_the_image(plan: Any) -> None:
    registry = Registry(newest=PATCHED)
    registry.branches = RELEASE
    assert plan(registry, report("openssl")).plan is not None


@pytest.mark.parametrize(
    ("content", "advice"),
    [
        (report("openssl"), "the distribution offers no fixed version for this base"),
        (report("absent"), "the distribution offers no fixed version for this base"),
        (report("openssl", kind="lang-pkgs"), "Application packages and secrets are in the log"),
        ({"Results": [{"Class": "secret", "Secrets": [{}]}]}, "Application packages and secrets"),
    ],
)
def test_wp007_a_newer_base_that_fixes_nothing_is_not_proposed(
    plan: Any, content: dict[str, Any], advice: str
) -> None:
    result = plan(Registry(UNPINNED, newest=SAME), content)
    assert (result.code, result.plan) == (0, None)
    assert advice in result.summary


def test_wp007_the_base_stays_when_the_pins_alone_fix_the_image(plan: Any) -> None:
    result = plan(Registry(current=ARCHIVE, newest=PATCHED), report("libc6"))
    assert result.plan["changes"] == [PACKAGE_CHANGE]
    assert result.plan["created"] == ""


def test_wp007_the_pins_take_the_versions_of_the_base_that_is_kept(plan: Any) -> None:
    other = Image(SAME.installed, {"libc6": 8, "zlib1g": 8})
    result = plan(Registry(current=ARCHIVE, newest=other), report("libc6"))
    assert result.plan["changes"] == [PACKAGE_CHANGE]


def test_wp007_newer_pins_that_fix_nothing_are_not_proposed(plan: Any) -> None:
    result = plan(Registry(current=Image({}, {"libc6": 7})), report("openssl"))
    assert (result.code, result.plan) == (0, None)


def test_wp007_an_older_version_is_never_proposed(plan: Any) -> None:
    registry = Registry(DOCKERFILE.replace("zlib1g=5", "zlib1g=9"), newest=PATCHED)
    assert plan(registry, report("openssl")).plan["changes"] == [BASE_CHANGE, PACKAGE_CHANGE]


@pytest.mark.parametrize(
    "created", ["0001-01-01T00:00:00Z", "1980-01-01T00:00:01Z", "9999-01-01", "@someone", None]
)
def test_wp007_an_implausible_build_date_is_unknown(plan: Any, created: str | None) -> None:
    registry = Registry(newest=PATCHED)
    registry.created = created  # type: ignore[assignment]
    assert plan(registry, report("openssl")).plan["created"] == ""


def test_wp007_a_build_date_in_the_future_is_unknown(plan: Any) -> None:
    registry = Registry(newest=PATCHED)
    registry.created = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert plan(registry, report("openssl")).plan["created"] == ""


def test_wp007_pins_that_were_not_checked_are_reported(plan: Any) -> None:
    dockerfile = f'{UNPINNED}RUN apt-get install "foo=1.0`"\n'
    assert 'were not checked: `"foo=1.0"`.' in plan(Registry(dockerfile), report("openssl")).summary


@pytest.mark.parametrize(
    ("dockerfile", "content"),
    [
        (f"ARG B=python:3.13-slim@{OLD}\nFROM $B\n", report("openssl")),
        (f"{UNPINNED}RUN apt-get install a1=1\nRUN apt-get install a1=2\n", report("openssl")),
        (UNPINNED, report("--help")),
        (UNPINNED, report("openssl", fixed="1 | @someone")),
    ],
)
def test_wp007_what_the_planner_does_not_understand_is_an_error(
    plan: Any, dockerfile: str, content: dict[str, Any]
) -> None:
    assert plan(Registry(dockerfile), content)[:2] == (1, None)


class GitHub:
    def __init__(self, *, has_pull: bool = False, main: str = MAIN) -> None:
        self.has_pull, self.main = has_pull, main
        self.writes: dict[tuple[str, str], dict[str, Any]] = {}

    def __call__(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        name, _, query = path.removeprefix("repos/a/b/").partition("?")
        if method != "GET":
            assert body is not None
            self.writes[method, name] = body
            return {"sha": f"new-{name}", "html_url": "https://example.invalid/1"}
        if name == "pulls":
            assert query == "state=open&base=main&head=a:image-refresh"
            other = {"ref": "other", "repo": {"full_name": "a/b"}}
            fork = {"ref": "image-refresh", "repo": {"full_name": "a/c"}}
            own = {"ref": "image-refresh", "repo": {"full_name": "a/b"}}
            heads = [other, fork, *([own] if self.has_pull else [])]
            return [{"number": number, "head": head} for number, head in enumerate(heads, 5)]
        return {
            "git/ref/heads/main": {"object": {"sha": self.main}},
            "contents/Dockerfile": {"content": base64.b64encode(DOCKERFILE.encode()).decode()},
            f"git/commits/{MAIN}": {"tree": {"sha": "base-tree"}},
            "git/matching-refs/heads/image-refresh": [
                {"ref": "refs/heads/image-refresh-old"},
                *([{"ref": "refs/heads/image-refresh"}] if self.has_pull else []),
            ],
        }[name]


def propose(images: pytest.MonkeyPatch, github: GitHub, content: dict[str, Any] | None) -> int:
    module = importlib.import_module("propose_refresh")
    images.setattr(importlib.import_module("pull_request"), "api", github)
    images.setenv("PLAN", json.dumps(content) if content else "")
    images.setattr("sys.argv", ["propose", "a/b", MAIN, "./Dockerfile"])
    result: int = module.main()
    return result


@pytest.mark.parametrize("has_pull", [False, True])
def test_wp007_the_patch_is_proposed_and_never_merged(
    images: pytest.MonkeyPatch,
    has_pull: bool,  # noqa: FBT001
) -> None:
    github = GitHub(has_pull=has_pull)
    assert propose(images, github, PLAN) == 0
    reference = ("PATCH", "git/refs/heads/image-refresh") if has_pull else ("POST", "git/refs")
    pull = ("PATCH", "pulls/7") if has_pull else ("POST", "pulls")
    assert list(github.writes) == [
        ("POST", "git/trees"),
        ("POST", "git/commits"),
        reference,
        pull,
    ]
    assert github.writes[reference].get("force", False) is has_pull
    entry = github.writes["POST", "git/trees"]["tree"][0]
    assert entry["path"] == "Dockerfile"
    expected = DOCKERFILE.replace(f"python:3.13-slim@{OLD}", f"python:3.13-slim@{NEW}")
    assert entry["content"] == expected.replace("    libc6=5", "    libc6=7")
    commit = github.writes["POST", "git/commits"]
    assert commit["message"].startswith("fix(image): ")
    assert commit["parents"] == [MAIN]
    body = github.writes[pull]["body"]
    assert "published image: CVE-2026-1 in openssl." in body
    assert "It does not fix: CVE-2026-1 in zlib1g." in body
    assert "built on 2026-12-19" in body
    assert "The merge does not replace that record" in body


def test_wp007_an_unknown_build_date_is_said(images: pytest.MonkeyPatch) -> None:
    github = GitHub()
    assert propose(images, github, PLAN | {"created": ""}) == 0
    assert "built on an unknown date" in github.writes["POST", "pulls"]["body"]


def test_wp007_a_pull_request_that_is_no_longer_the_patch_is_closed(
    images: pytest.MonkeyPatch,
) -> None:
    github = GitHub(has_pull=True)
    assert propose(images, github, None) == 0
    assert list(github.writes) == [("PATCH", "pulls/7")]
    assert github.writes["PATCH", "pulls/7"]["state"] == "closed"
    assert "no longer needed" in github.writes["PATCH", "pulls/7"]["body"]
    without_pull = GitHub()
    assert propose(images, without_pull, None) == 0
    assert without_pull.writes == {}


def test_wp007_a_run_of_an_older_main_changes_nothing(images: pytest.MonkeyPatch) -> None:
    for content, code in ((PLAN, 1), (None, 0)):
        github = GitHub(has_pull=True, main="1" * 40)
        assert propose(images, github, content) == code
        assert github.writes == {}


@pytest.mark.parametrize(
    "content",
    [
        {"changes": [BASE_CHANGE | {"new": f"evil:1@{NEW}"}]},
        {"changes": [BASE_CHANGE | {"new": "python:3.13-slim"}]},
        {"changes": [PACKAGE_CHANGE | {"new": "other=1"}]},
        {"changes": [PACKAGE_CHANGE | {"new": "libc6=7;curl"}]},
        {"changes": [{"old": "RUN", "new": "RUN curl"}]},
        {"changes": [{"old": "absent=1", "new": "absent=2"}]},
        {"changes": []},
        {"fixed": []},
        {"fixed": ["@someone"]},
        {"fixed": ["CVE-2026-1"]},
        {"remaining": ["@someone"]},
        {"created": "today @someone"},
    ],
)
def test_wp007_a_plan_that_changes_anything_else_is_refused(
    images: pytest.MonkeyPatch, content: dict[str, Any]
) -> None:
    github = GitHub()
    assert propose(images, github, PLAN | content) == 1
    assert github.writes == {}

import base64
import importlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.support import ROOT

MAIN = "0" * 40
OLD, NEW = "0" * 64, "1" * 64
WEEK_OLD, YOUNG = "2026-12-17T12:00:00Z", "2026-12-17T12:01:00Z"
NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
URL = "https://github.com/a/tool/releases/download/{tag}/tool_{version}_"
IMAGE = f"moby/buildkit:v1.0.0@sha256:{OLD}"
SCRIPT = f'image="{IMAGE}"\necho moby/buildkit:v1.0.0\n'


def manifest(url: str = URL, tag: str = "v1.9.0") -> dict[str, Any]:
    assets = {
        platform: {"tag": tag, "url": f"{url}{platform}", "sha256": OLD} for platform in ("x", "y")
    }
    return {"tool": {"binary": "tool", "assets": assets}}


def release(tag: str, published: str = WEEK_OLD, **asset: Any) -> dict[str, Any]:
    dates = {"created_at": WEEK_OLD, "updated_at": WEEK_OLD, "digest": f"sha256:{NEW}"}
    names = [f"tool_{tag.removeprefix('v')}_{platform}" for platform in ("x", "y")]
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "published_at": published,
        "assets": [dates | {"name": names[0]}, dates | {"name": names[1]} | asset],
    }


def hub_tag(name: str, pushed: str | None = WEEK_OLD, sha256: str = NEW) -> dict[str, Any]:
    return {"name": name, "tag_last_pushed": pushed, "digest": f"sha256:{sha256}"}


class Clock(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> "Clock":
        return cls(2026, 12, 24, 12, tzinfo=tz)


@pytest.fixture
def images(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.syspath_prepend(str(ROOT / "images"))
    return monkeypatch


@pytest.fixture
def plan(images: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Any:
    def planned(
        releases: list[dict[str, Any]],
        tags: list[dict[str, Any]] | None = None,
        tools: dict[str, Any] | None = None,
        served: str = NEW,
        **options: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        module = importlib.import_module("plan_tools")
        found = tags or [hub_tag("v1.0.0", sha256=OLD)]

        def run(*command: str) -> str:
            if options.get("broken", "nothing") in command[-1]:
                raise subprocess.CalledProcessError(1, command)
            if command[0] == "gh":
                return json.dumps(releases)
            if command[0] == "crane":
                return f"sha256:{served}\n"
            assert command[-1].startswith(
                "https://hub.docker.com/v2/repositories/moby/buildkit/tags"
            )
            if "?" not in command[-1]:
                return json.dumps(found[0])
            is_last = command[-1].endswith(f"&page={options.get('pages', 1)}")
            return json.dumps({"results": found if is_last else [], "next": not is_last or None})

        (tmp_path / "images").mkdir(exist_ok=True)
        (tmp_path / "tools.json").write_text(json.dumps(tools or manifest()))
        (tmp_path / "images" / "build.sh").write_text(SCRIPT)
        summary = tmp_path / "summary.md"
        summary.write_text("")
        images.setattr(module, "run", run)
        images.setattr(module, "ROOT", tmp_path)
        images.setattr(module, "SCRIPTS", ("images/build.sh",))
        images.setattr(module, "datetime", Clock)
        images.setattr("sys.argv", ["plan", str(summary)])
        assert module.main() == (3 if "broken" in options else 0)
        output = capsys.readouterr().out
        return json.loads(output) if output else None, summary.read_text()

    return planned


def test_wp007_the_newest_release_whose_files_are_seven_days_old_is_proposed(plan: Any) -> None:
    content, summary = plan([release("v1.11.0", YOUNG), release("v1.9.1"), release("v1.10.0")])
    assert content["tools"] == {
        "tool": {"tag": "v1.10.0", "sha256": {"x": NEW, "y": NEW}, "published": "2026-12-17"}
    }
    assert "| tool | v1.9.0 | v1.10.0 | v1.11.0 waits until 2026-12-24 |" in summary


@pytest.mark.parametrize(
    ("asset", "note"),
    [
        ({"updated_at": YOUNG}, "v2.0.0 waits until 2026-12-24"),
        ({"created_at": YOUNG}, "v2.0.0 waits until 2026-12-24"),
        ({"created_at": None}, "v2.0.0 has a file without a date or a hash"),
        ({"digest": None}, "v2.0.0 has a file without a date or a hash"),
        ({"name": "other"}, "v2.0.0 has a file without a date or a hash"),
    ],
)
def test_wp007_every_file_of_a_release_needs_its_own_date(
    plan: Any, asset: dict[str, Any], note: str
) -> None:
    content, summary = plan([release("v2.0.0", **asset)])
    assert content is None
    assert note in summary


@pytest.mark.parametrize(
    "other",
    [
        release("v1.9.0"),
        release("v1.8.0"),
        release("2.0.0"),
        release("v2.0.0-rc.1"),
        release("nightly"),
        release("v2.0.0") | {"draft": True},
        release("v2.0.0") | {"prerelease": True},
    ],
)
def test_wp007_other_releases_are_not_proposed(plan: Any, other: dict[str, Any]) -> None:
    assert plan([other])[0] is None


def test_wp007_files_dated_only_by_their_publisher_are_reported_and_not_proposed(plan: Any) -> None:
    tools = manifest("https://releases.hashicorp.com/terraform/{version}/", "1.9.0")
    content, summary = plan([release("v1.10.0")], tools=tools)
    assert content is None
    assert "1.10.0 exists: nobody but its publisher dates its files" in summary
    assert "by hand" in plan([], tools=manifest("https://example.invalid/"))[1]


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ([hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0")], "v1.1.0"),
        ([hub_tag("v1.0.0")], "v1.0.0"),
        ([hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0", YOUNG)], None),
        ([hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0", None)], None),
        ([hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0-rootless")], None),
        ([hub_tag("v1.0.0", sha256=OLD), hub_tag("v0.9.0")], None),
    ],
)
def test_wp007_images_of_scripts_are_dated_by_docker_hub(
    plan: Any, tags: list[dict[str, Any]], expected: str | None
) -> None:
    content, _ = plan([], tags)
    if expected is None:
        assert content is None
    else:
        new = {"new": f"moby/buildkit:{expected}@sha256:{NEW}", "published": "2026-12-17"}
        assert content["images"] == {IMAGE: new}


def test_wp007_every_page_of_the_tags_is_read(plan: Any) -> None:
    content, _ = plan([], [hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0")], pages=2)
    assert content["images"][IMAGE]["new"].startswith("moby/buildkit:v1.1.0@")


def test_wp007_files_of_two_repositories_are_not_one_tool(plan: Any) -> None:
    tools = manifest()
    assets = tools["tool"]["assets"]
    assets["y"]["url"] = assets["y"]["url"].replace("/a/tool/", "/b/tool/")
    content, summary = plan([release("v1.10.0")], tools=tools)
    assert content is None
    assert "by hand" in summary


@pytest.mark.parametrize(
    ("broken", "updated"), [("repos/a/", {"images"}), ("/moby/", {"tools"}), ("repos/b/", None)]
)
def test_wp007_a_failed_lookup_is_reported_and_does_not_stop_the_others(
    plan: Any, broken: str, updated: set[str] | None
) -> None:
    other = manifest(URL.replace("/a/tool/", "/b/tool/"))["tool"]
    content, summary = plan(
        [release("v1.10.0")],
        [hub_tag("v1.0.0", sha256=OLD), hub_tag("v1.1.0")],
        {"other": other} | manifest(),
        broken=broken,
    )
    assert summary.count("could not be looked up") == 1
    if updated is None:
        assert content["tools"].keys() == {"tool"}
    else:
        assert "other" in content["tools"]
        assert ("tool" in content["tools"]) is ("tools" in updated)
        assert (IMAGE in content["images"]) is ("images" in updated)


def test_wp007_a_failed_lookup_ends_red_and_closes_no_pull_request() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/tools-update.yml").read_text())["jobs"]
    has_result = "(needs.plan.outputs.plan != '' || needs.plan.outputs.failed != 'true')"
    assert jobs["propose"]["if"] == f"${{{{ github.ref == 'refs/heads/main' && {has_result} }}}}"
    assert jobs["verdict"]["if"] == "${{ needs.plan.outputs.failed == 'true' }}"
    assert jobs["verdict"]["steps"][-1]["run"].endswith("exit 1\n")


def test_wp007_an_image_that_changes_while_it_is_read_is_not_proposed(plan: Any) -> None:
    content, summary = plan([], [hub_tag("v1.0.0")], served="2" * 64)
    assert content is None
    assert "changed while it was read" in summary


TOOL = {"tag": "v1.10.0", "sha256": {"x": NEW, "y": NEW}, "published": "2026-12-17"}
BUILDKIT = {"new": f"moby/buildkit:v1.1.0@sha256:{NEW}", "published": "2026-12-17"}
PLAN = {"tools": {"tool": TOOL}, "images": {IMAGE: BUILDKIT}}


class GitHub:
    def __init__(self) -> None:
        self.writes: dict[tuple[str, str], dict[str, Any]] = {}
        self.files = {
            "tools.json": f"{json.dumps(manifest(), indent=2)}\n",
            "images/build.sh": SCRIPT,
            "tests/image-pipeline.sh": "true\n",
        }

    def __call__(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        name = path.removeprefix("repos/a/b/").partition("?")[0]
        if method != "GET":
            assert body is not None
            self.writes[method, name] = body
            return {"sha": f"new-{name}", "html_url": "https://example.invalid/1"}
        if name.startswith("contents/"):
            text = self.files[name.removeprefix("contents/")]
            return {"content": base64.b64encode(text.encode()).decode()}
        return {
            "git/ref/heads/main": {"object": {"sha": MAIN}},
            f"git/commits/{MAIN}": {"tree": {"sha": "base-tree"}},
        }.get(name, [])


def propose(images: pytest.MonkeyPatch, github: GitHub, content: dict[str, Any]) -> int:
    module = importlib.import_module("propose_tools")
    images.setattr(importlib.import_module("pull_request"), "api", github)
    images.setenv("PLAN", json.dumps(content))
    images.setattr("sys.argv", ["propose", "a/b", MAIN])
    result: int = module.main()
    return result


def test_wp007_one_pull_request_updates_the_tools_and_the_images(
    images: pytest.MonkeyPatch,
) -> None:
    github = GitHub()
    assert propose(images, github, PLAN) == 0
    assert [method for method, _ in github.writes] == ["POST"] * 4
    entries = github.writes["POST", "git/trees"]["tree"]
    files = {entry["path"]: (entry["mode"], entry["content"]) for entry in entries}
    tools = github.files["tools.json"].replace("v1.9.0", "v1.10.0").replace(OLD, NEW)
    script = f'image="moby/buildkit:v1.1.0@sha256:{NEW}"\necho moby/buildkit:v1.0.0\n'
    assert files == {"tools.json": ("100644", tools), "images/build.sh": ("100755", script)}
    pull = github.writes["POST", "pulls"]
    assert pull["head"] == "tools-update"
    assert "- `tool`: `v1.9.0` to `v1.10.0`, published on 2026-12-17" in pull["body"]
    assert "- `moby/buildkit`: `v1.0.0` to `v1.1.0`, published on 2026-12-17" in pull["body"]


def test_wp007_an_image_of_two_scripts_is_updated_in_both(images: pytest.MonkeyPatch) -> None:
    github = GitHub()
    github.files["tests/image-pipeline.sh"] = f"true\n{SCRIPT}"
    assert propose(images, github, PLAN) == 0
    entries = github.writes["POST", "git/trees"]["tree"]
    new = f"moby/buildkit:v1.1.0@sha256:{NEW}"
    assert {entry["path"] for entry in entries if new in entry["content"]} == {
        "images/build.sh",
        "tests/image-pipeline.sh",
    }
    assert github.writes["POST", "pulls"]["body"].count("`moby/buildkit`") == 1


@pytest.mark.parametrize(
    "content",
    [
        {"tools": {}, "images": {}},
        {"tools": {"other": TOOL}},
        {"tools": {"tool": TOOL | {"sha256": {"x": NEW}}}},
        {"tools": {"tool": TOOL | {"sha256": {"x": NEW, "y": "evil"}}}},
        {"tools": {"tool": TOOL | {"tag": "v1.8.0"}}},
        {"tools": {"tool": TOOL | {"tag": "v1.10.0/../../evil"}}},
        {"tools": {"tool": TOOL | {"published": "@someone"}}},
        {"images": {IMAGE: BUILDKIT | {"new": f"evil/buildkit:v1.1.0@sha256:{NEW}"}}},
        {"images": {IMAGE: BUILDKIT | {"new": f"moby/buildkit:v0.9.0@sha256:{NEW}"}}},
        {"images": {IMAGE: BUILDKIT | {"new": '"; curl evil'}}},
        {"images": {"true": BUILDKIT}},
        {"images": {IMAGE.replace("v1.0.0", "v1.0.1"): BUILDKIT}},
    ],
)
def test_wp007_a_plan_that_is_not_a_newer_pin_is_refused(
    images: pytest.MonkeyPatch, content: dict[str, Any]
) -> None:
    github = GitHub()
    assert propose(images, github, PLAN | content) == 1
    assert github.writes == {}


def test_wp007_the_weekly_job_reads_every_pinned_tool_and_image(images: pytest.MonkeyPatch) -> None:
    images.syspath_prepend(str(ROOT / "images"))
    pinned = importlib.import_module("pinned_tools")
    text = (ROOT / "tools.json").read_text()
    assert f"{json.dumps(json.loads(text), indent=2)}\n" == text
    scripts = {
        path.relative_to(ROOT).as_posix()
        for directory in ("images", "setup", "tests")
        for path in (ROOT / directory).rglob("*.sh")
        if "@sha256:" in path.read_text() and pinned.SCRIPT_IMAGE.search(path.read_text())
    }
    assert scripts == set(pinned.SCRIPTS)

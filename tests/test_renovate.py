import json
import re
from pathlib import Path
from typing import Any

from tests.support import ROOT

PRESET: dict[str, Any] = json.loads((ROOT / "default.json").read_text())


def matches(manager: dict[str, Any], path: Path) -> list[dict[str, str]]:
    pattern = manager["matchStrings"][0].replace("(?<", "(?P<")
    return [match.groupdict() for match in re.finditer(pattern, path.read_text())]


def test_wp007_third_parties_wait_seven_days_and_only_submodules_do_not() -> None:
    assert PRESET["minimumReleaseAge"] == "7 days"
    assert PRESET["minimumReleaseAgeBehaviour"] == "timestamp-required"
    assert PRESET["internalChecksFilter"] == "strict"
    assert PRESET["automerge"] is False
    exempt = [rule for rule in PRESET["packageRules"] if "minimumReleaseAge" in rule]
    assert [rule["matchManagers"] for rule in exempt] == [["git-submodules"]]


def test_wp007_every_tool_and_pinned_image_is_updated() -> None:
    releases, terraform, images = PRESET["customManagers"]
    tools = json.loads((ROOT / "tools.json").read_text())
    found = matches(releases, ROOT / "tools.json") + matches(terraform, ROOT / "tools.json")
    assert len(found) == sum(len(tool["assets"]) for tool in tools.values())
    for script in ("images/build.sh", "tests/image-pipeline.sh"):
        assert len(matches(images, ROOT / script)) == 1


def test_wp007_the_local_node_version_moves_with_the_web_base_image() -> None:
    rule = next(rule for rule in PRESET["packageRules"] if "groupName" in rule)
    assert rule["matchDatasources"] == ["node-version", "docker"]
    assert rule["matchPackageNames"] == ["node"]
    assert rule["semanticCommitType"] == "fix"


def test_wp007_this_repository_uses_its_own_preset_and_ignores_no_more_files() -> None:
    own = json.loads((ROOT / "renovate.json").read_text())
    assert own["extends"] == ["local>Bastianciito/myjcard-ci"]
    assert set(PRESET["ignorePaths"]) <= set(own["ignorePaths"])

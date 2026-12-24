import signal
from collections.abc import Iterator
from pathlib import PurePath
from types import FrameType

import pytest
import yaml

from no_comments.registry import scan_file
from workflow_policy.rules import workflow_findings

DEADLINE_SECONDS = 10
REPETITIONS = 20_000
LINES = 40


@pytest.fixture(autouse=True)
def deadline() -> Iterator[None]:
    def stop(_signal: int, _frame: FrameType | None) -> None:
        pytest.fail("the check does not finish in time")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(DEADLINE_SECONDS)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


def findings(step: dict[str, object]) -> str:
    job = {"runs-on": "ubuntu-24.04", "permissions": {}, "steps": [step]}
    document = {"on": "push", "permissions": {"contents": "read"}, "jobs": {"a": job}}
    return "\n".join(workflow_findings(yaml.safe_dump(document), is_public=True))


@pytest.mark.parametrize("hostile", ["${{ " + "''" * 40, "${{'" * REPETITIONS, "${{" * REPETITIONS])
def test_wp007_hostile_expressions_finish_quickly(hostile: str) -> None:
    found = findings({"uses": "docker://a/b", "with": {"args": hostile}, "name": hostile})
    assert "with.args: an expression" in found
    assert findings({"uses": "a/b@" + "0" * 40, "if": hostile}) == ""


def test_wp007_an_unterminated_expression_hides_no_secret() -> None:
    assert "uses a secret" in findings({"run": "true", "env": {"A": "${{ secrets.KEY"}})
    assert "uses a secret" in findings(
        {"run": "true", "env": {"A": "${{ ' }} ${{ '' + secrets.KEY }}"}}
    )


@pytest.mark.parametrize(
    ("repeated", "end"),
    [
        (" -u A=b", " x"),
        ("env -u A=b ", "x"),
        ("git config ", ""),
        ("base64 <<<", ""),
        ("$TOKEN ", ""),
        ("TOKEN", ""),
        ("curl ", ""),
        ("a/", ""),
        ("docker run ", ""),
    ],
)
def test_wp007_hostile_scripts_finish_quickly(repeated: str, end: str) -> None:
    prefix = {" -u A=b": "env", "TOKEN": "$"}.get(repeated, "")
    line = prefix + repeated * ((990 - len(prefix)) // len(repeated)) + end
    findings({"run": f"{line}\n" * LINES})
    assert "a line is longer than" in findings({"run": repeated * REPETITIONS})
    assert "a line is longer than" in findings({"run": f"{repeated} \\\n" * REPETITIONS})


@pytest.mark.parametrize("name", ["a.sh", "Dockerfile"])
def test_wp007_nested_arithmetic_finishes_quickly(name: str) -> None:
    prefix = "RUN " if name == "Dockerfile" else ""
    assert scan_file(PurePath(name), f"{prefix}{'$((' * 100}".encode())


def test_wp007_yaml_aliases_are_refused_before_they_grow() -> None:
    levels = "".join(
        f"l{level}: &l{level} [{', '.join([f'*l{level - 1}'] * 10)}]\n" for level in range(1, 10)
    )
    found = workflow_findings(f"l0: &l0 [{'a, ' * 10}]\n{levels}", is_public=True)
    assert found == ["cannot be parsed: aliases are not allowed"]
    assert "aliases" in workflow_findings("a: &a {b: c}\nd:\n  <<: *a\n", is_public=True)[0]

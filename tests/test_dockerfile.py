import importlib
from typing import Any

import pytest

from tests.support import ROOT

DIGEST = f"sha256:{'0' * 64}"
BASE = f"python:3.13-slim@{DIGEST}"


@pytest.fixture
def dockerfile(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(ROOT / "images"))
    return importlib.import_module("dockerfile")


def pins(dockerfile: Any, body: str) -> tuple[list[str], list[str]]:
    stage = dockerfile.final_stage(f"FROM {BASE}\n{body}\n")
    return [pin.text for pin in stage.pins], stage.skipped


@pytest.mark.parametrize(
    "text",
    [
        f"FROM {BASE}",
        f"  from --platform=linux/amd64 {BASE} as a",
        f"FROM \\\n  {BASE}",
        f"FROM {BASE} AS a\nFROM A",
        f"FROM {BASE}\nRUN cat <<EOF\nFROM other\nEOF",
        f"FROM {BASE}\nRUN true \\\n\n  && true",
        f"FROM {BASE}\nRUN cat <<EOF\n  EOF\nFROM other\nEOF",
        f"FROM {BASE}\nRUN cat <<-EOF\nFROM other\n\t\tEOF",
    ],
)
def test_wp007_the_final_base_is_found(dockerfile: Any, text: str) -> None:
    assert dockerfile.final_stage(text).base.text == BASE


@pytest.mark.parametrize(
    "text",
    [
        "",
        "RUN true",
        f"ARG B={BASE}\nFROM $B",
        f"FROM python@{DIGEST}",
        "FROM python:3.13",
        f"FROM example.invalid:5000/a:1@{DIGEST}",
        f"FROM {BASE} AS a\nFROM 0",
        f"FROM {BASE} a",
        f"FROM {BASE}\nRUN cat <<EOF\nFROM other",
        f"# escape=`\nFROM {BASE}",
        f"FROM {BASE}\n=",
    ],
)
def test_wp007_a_base_that_is_not_understood_is_an_error(dockerfile: Any, text: str) -> None:
    with pytest.raises(dockerfile.DockerfileError):
        dockerfile.final_stage(text)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "RUN apt-get update && apt-get install -y a1 \\\n b1=1.0 \\\n c1=1:2~3+b",
            ["b1=1.0", "c1=1:2~3+b"],
        ),
        ("RUN apt install b1=1.0; true", ["b1=1.0"]),
        ("RUN <<EOF\napt-get install b1=1.0\nX=1 true\nEOF", ["b1=1.0"]),
        ("RUN apt-get -o A=1 install -o B=2 b1=1.0", ["b1=1.0"]),
        ("RUN apt-get update -o A=1", []),
        ("ENV perl=5\nRUN perl=5 true\nLABEL a1=1", []),
    ],
)
def test_wp007_pins_are_read_only_where_packages_are_installed(
    dockerfile: Any, body: str, expected: list[str]
) -> None:
    assert pins(dockerfile, body) == (expected, [])


@pytest.mark.parametrize("pin", ['"foo=1.0"', "foo:amd64=1.0", "foo=$FOO", "'foo=1.0'"])
def test_wp007_pins_that_cannot_be_read_are_reported(dockerfile: Any, pin: str) -> None:
    assert pins(dockerfile, f"RUN apt-get install {pin} bar=1") == (["bar=1"], [pin])
    exec_form = f'RUN ["apt-get", "install", {pin}]'
    assert pins(dockerfile, exec_form) == ([], [exec_form.removeprefix("RUN ")])


def test_wp007_a_pin_of_two_stages_can_change_its_length(dockerfile: Any) -> None:
    text = f"FROM {BASE} AS a\nRUN apt-get install foo=1.9 bar=1\n"
    text += f"FROM {BASE}\nRUN apt-get install foo=1.9 bar=1\n"
    assert dockerfile.replaced(text, "foo=1.9", "foo=1.10") == text.replace("1.9", "1.10")


def test_wp007_only_images_and_installed_pins_are_replaced(dockerfile: Any) -> None:
    text = f"FROM {BASE}\nENV foo=1.0\nRUN foo=1.0 apt-get install \\\n  foo=1.0; echo foo=1.0\n"
    new = dockerfile.replaced(text, "foo=1.0", "foo=1.10")
    assert new == text.replace("  foo=1.0;", "  foo=1.10;")
    with pytest.raises(dockerfile.DockerfileError):
        dockerfile.replaced(text, "bar=1.0", "bar=1.1")

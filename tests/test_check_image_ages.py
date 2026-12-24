import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import check_image_ages
from check_image_ages import EXCEPTIONS, AgeError, findings
from tests.support import repository

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
DIGEST = f"sha256:{'0' * 64}"
IMAGE = f"ghcr.io/a/tool:1.0@{DIGEST}"
DOCKERFILE = f"FROM {IMAGE} AS tool\n"
WORKFLOW = ".github/workflows/a.yml"
EXCEPTION = {"image": IMAGE, "evidence": "https://example.invalid/1", "decision": "DEC-1"}


def attested(*stamps: tuple[str, timedelta]) -> str:
    return json.dumps(
        [
            {
                "verificationResult": {
                    "verifiedTimestamps": [{"type": kind, "timestamp": (NOW - age).isoformat()}]
                }
            }
            for kind, age in stamps
        ]
    )


@pytest.fixture
def ages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    def found(answer: str | None, **files: str) -> tuple[list[str], list[tuple[str, ...]]]:
        commands: list[tuple[str, ...]] = []

        def run(*command: str) -> str:
            commands.append(command)
            if answer is None:
                raise AgeError("no attestations found")
            return answer

        monkeypatch.setattr(check_image_ages, "run", run)
        names = {"DOCKERFILE": "Dockerfile", "EXCEPTIONS": EXCEPTIONS}
        content = {names.get(name, name): text for name, text in files.items()}
        directory = tmp_path / str(len(list(tmp_path.iterdir())))
        return findings(repository(directory, content), "Owner", NOW), commands

    return found


def test_wp007_an_image_waits_seven_days_from_its_independent_date(ages: Any) -> None:
    week = timedelta(days=7)
    found, commands = ages(attested(("Tlog", week)), DOCKERFILE=DOCKERFILE)
    assert found == []
    assert commands == [
        ("gh", "attestation", "verify", f"oci://{IMAGE}", "--owner", "a", "--format", "json")
    ]
    young = attested(("TimestampAuthority", week - timedelta(minutes=1)))
    found, _ = ages(young, DOCKERFILE=DOCKERFILE)
    assert found == [f"Dockerfile:1: {IMAGE} is too new: run again after 2026-12-24 12:01 UTC"]
    assert ages(attested(("Tlog", timedelta()), ("Tlog", week)), DOCKERFILE=DOCKERFILE)[0] == []


@pytest.mark.parametrize("image", ["ghcr.io/owner-other/a", "GHCR.io/A/b"])
def test_wp007_an_image_of_another_owner_is_dated(ages: Any, image: str) -> None:
    young = attested(("Tlog", timedelta()))
    found, commands = ages(young, DOCKERFILE=f"FROM {image}:1@{DIGEST}\n")
    assert len(found) == 1
    assert "is too new" in found[0]
    assert commands[0][5] == image.split("/")[1]


@pytest.mark.parametrize("answer", [None, "[]", attested(("Publisher", timedelta(days=99)))])
def test_wp007_an_image_without_an_independent_date_fails(ages: Any, answer: str | None) -> None:
    found, _ = ages(answer, DOCKERFILE=DOCKERFILE)
    assert len(found) == 1
    assert "cannot be proved" in found[0]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Dockerfile", "FROM ghcr.io/a/tool:1.0\n"),
        ("Dockerfile", f"FROM quay.io/a/tool:1.0@{DIGEST}\n"),
        ("a.Dockerfile", "COPY --chown=1 --from=ghcr.io/a/tool /a /a\n"),
        ("compose.yaml", "services:\n  a:\n    image: quay.io/a/tool:1.0\n"),
        ("run.sh", f'image="registry.example:5000/a@{DIGEST}"\n'),
        ("run.sh", "docker run --rm registry:5000/a/tool:1.0\n"),
        ("run.bash", f'image="$NAME@{DIGEST}"\n'),
        ("run.sh", "crane copy docker://$NAME a\n"),
        ("Dockerfile", f"FROM 10.0.0.1/a/tool:1.0@{DIGEST}\n"),
        ("Dockerfile", f"FROM registry:5000/a/tool:1.0@{DIGEST}\n"),
        ("Dockerfile", "FROM localhost/a/tool:1.0\n"),
        ("Dockerfile", f"FROM Registry/a/tool:1.0@{DIGEST}\n"),
        ("Dockerfile", "FROM --platform=a \\\n  ghcr.io/a/tool:1.0 \\\n AS a\n"),
        ("Dockerfile", "ARG NAME=a/tool\nFROM ghcr.io/$NAME:1.0\n"),
        ("Dockerfile", f"FROM a:${{TAG}}@{DIGEST}\n"),
        ("Dockerfile", "RUN --mount=type=bind,from=ghcr.io/a/tool,target=/a true\n"),
        ("Dockerfile", 'RUN --network=none "--mount=from=ghcr.io/a/tool" true\n'),
        ("Dockerfile", "ONBUILD COPY --from=ghcr.io/a/tool /a /a\n"),
        ("Dockerfile", "FROM ghcr.io/a/tool\n"),
        ("Containerfile", "FROM ghcr.io/a/tool:1.0\n"),
        ("a.containerfile", "FROM ghcr.io/a/tool:1.0\n"),
        ("Dockerfile.web", "FROM ghcr.io/a/tool:1.0\n"),
        (WORKFLOW, "jobs: {a: {steps: [{uses: docker://ghcr.io/a/tool:1.0}]}}\n"),
        (WORKFLOW, "jobs:\n  a:\n    container: ghcr.io/a/tool\n"),
        (WORKFLOW, "jobs: {a: {container: {image: '${{ matrix.image }}'}}}\n"),
        ("action.yml", "runs:\n  using: docker\n  image: docker://ghcr.io/a/tool\n"),
        ("compose.yaml", "x-image: &image ghcr.io/a/tool\nservices: {a: {image: *image}}\n"),
        ("compose.yaml", "services:\n  a:\n    image: >-\n      ghcr.io/a/tool\n"),
        ("compose.yaml", "services: {a: {image: '${IMAGE:-ghcr.io/a/tool}'}}\n"),
        ("compose.yaml", "build:\n  dockerfile_inline: |\n    FROM ghcr.io/a/tool\n"),
        ("compose.yaml", "additional_contexts:\n  a: docker-image://ghcr.io/a/tool\n"),
    ],
)
def test_wp007_images_that_nobody_else_dates_fail(ages: Any, name: str, text: str) -> None:
    found, commands = ages(attested(("Tlog", timedelta(days=99))), **{name: text})
    assert len(found) == 1
    assert "cannot be proved" in found[0]
    assert commands == []


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Dockerfile", f"FROM python:3.13@{DIGEST}\nFROM docker.io/a/b:1@{DIGEST}\n"),
        ("compose.yaml", f"services:\n  a:\n    image: ghcr.io/owner/myjcard-db@{DIGEST}\n"),
        ("run.sh", "curl https://example.invalid/a/b:1\n"),
        ("README.md", f"ghcr.io/a/tool@{DIGEST}\n"),
        ("Dockerfile.py", "FROM = 'ghcr.io/a/tool:1.0'\n"),
        ("Dockerfile", "FROM scratch AS a\nFROM a\nCOPY --from=a /a /a\nCOPY --from=0 /a /b\n"),
        ("Dockerfile", "RUN tool --from=$A --mount=from=$B\n"),
        (WORKFLOW, "container: node:24\nuses: docker://alpine:3\n"),
        ("action.yml", "runs:\n  using: docker\n  image: Dockerfile\n"),
        ("compose.yaml", "services: {a: {image: '${IMAGE:?set IMAGE}', container: $A}}\n"),
        ("compose.yaml", "services: {a: {image: 'ghcr.io/owner/a:${VERSION}'}}\n"),
        ("compose.yaml", "a: &a\n  b: [*a]\n? [image]\n: a\nimage:\n"),
    ],
)
def test_wp007_docker_hub_and_own_images_are_not_checked(ages: Any, name: str, text: str) -> None:
    assert ages(None, **{name: text}) == ([], [])


def test_wp007_a_recorded_exception_lets_a_new_image_through(ages: Any) -> None:
    exceptions = json.dumps([EXCEPTION])
    assert ages(None, DOCKERFILE=DOCKERFILE, EXCEPTIONS=exceptions) == ([], [])
    other = DOCKERFILE.replace("0" * 64, "1" * 64)
    found, _ = ages(attested(("Tlog", timedelta())), DOCKERFILE=other, EXCEPTIONS=exceptions)
    assert len(found) == 2
    assert "remove its exception" in found[0]


@pytest.mark.parametrize(
    "exceptions",
    [
        "{}",
        "[1]",
        "[",
        json.dumps([{"image": IMAGE}]),
        json.dumps([EXCEPTION | {"evidence": "trust me"}]),
        json.dumps([EXCEPTION | {"decision": "yes"}]),
    ],
)
def test_wp007_an_exception_without_evidence_and_decision_fails(ages: Any, exceptions: str) -> None:
    found, _ = ages(None, DOCKERFILE=DOCKERFILE, EXCEPTIONS=exceptions)
    assert len(found) == 1
    assert found[0].startswith(EXCEPTIONS)


def test_wp007_a_file_that_cannot_be_read_fails(ages: Any) -> None:
    files = {"a.yaml": "a: [\n", "Dockerfile": "RUN <<EOF\n"}
    found, _ = ages(None, **files)
    assert len(found) == 2
    assert all("cannot be read" in finding for finding in found)


def test_wp007_an_exception_needs_a_digest(ages: Any) -> None:
    exceptions = json.dumps([EXCEPTION | {"image": "ghcr.io/a/tool:1.0"}])
    found, _ = ages(None, DOCKERFILE="FROM ghcr.io/a/tool:1.0\n", EXCEPTIONS=exceptions)
    assert "not pinned by digest" in found[0]

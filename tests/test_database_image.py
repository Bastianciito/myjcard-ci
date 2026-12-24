import os
import subprocess
from pathlib import Path

import pytest

from tests.support import ROOT

IMAGE = f"ghcr.io/a/myjcard-db:1.0.0@sha256:{'0' * 64}"
REVISION = "a" * 40


def database_image(directory: Path, **environment: str) -> tuple[int, str, str]:
    log = directory / "docker.log"
    docker = directory / "docker"
    docker.write_text(f'#!/bin/sh\necho "$@" >>{log}\necho built\n')
    docker.chmod(0o755)
    path = f"{directory}:{ROOT / 'tests' / 'fixtures' / 'bin'}:{os.environ['PATH']}"
    result = subprocess.run(
        [str(ROOT / "images" / "database-image.sh"), "a/myjcard-db"],
        env={"PATH": path, **environment},
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout, log.read_text() if log.exists() else ""


def test_wp007_a_published_database_image_is_pulled_by_digest(tmp_path: Path) -> None:
    assert database_image(tmp_path, DATABASE_IMAGE=IMAGE) == (
        0,
        f"{IMAGE}\n",
        f"pull --quiet {IMAGE}\n",
    )


def test_wp007_before_the_first_release_the_database_is_built_from_a_commit_of_main(
    tmp_path: Path,
) -> None:
    code, image, log = database_image(tmp_path, DATABASE_REVISION=REVISION)
    assert (code, image) == (0, "myjcard-db:gate\n")
    assert log.endswith(f"https://github.com/a/myjcard-db.git#{REVISION}:image\n")


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"DATABASE_IMAGE": IMAGE, "DATABASE_REVISION": REVISION},
        {"DATABASE_IMAGE": "ghcr.io/a/myjcard-db:1.0.0"},
        {"DATABASE_REVISION": "main"},
        {"DATABASE_REVISION": REVISION[1:]},
        {"DATABASE_REVISION": REVISION, "FAKE_GH_POSITION": "ahead"},
        {"DATABASE_REVISION": REVISION, "FAKE_GH_POSITION": "diverged"},
    ],
)
def test_wp007_any_other_database_image_is_refused(
    tmp_path: Path, environment: dict[str, str]
) -> None:
    code, image, log = database_image(tmp_path, **environment)
    assert (code, image, log) == (1, "", "")

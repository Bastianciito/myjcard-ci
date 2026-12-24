import hashlib
from pathlib import Path

import pytest
import yaml

from tests.runner import Runner
from tests.support import ROOT
from tests.test_image_digest import content_hash

WORKFLOW = ROOT / ".github" / "workflows" / "image-build.yml"
FAKE_TRIVY = """\
mkdir -p "$RUNNER_TEMP/fake"
printf '#!/bin/sh\\nexit 0\\n' >"$RUNNER_TEMP/fake/trivy"
chmod +x "$RUNNER_TEMP/fake/trivy"
echo "$RUNNER_TEMP/fake" >>"$GITHUB_PATH"
"""
REPLACED_GATE = """\
printf '#!/bin/sh\\ntouch "$2"\\n' >"$MYJCARD_CI/images/scan.sh"
"""
REPLACED_SHELL_STARTUP = """\
echo 'trivy() { true; }; export -f trivy' >"$RUNNER_TEMP/startup"
echo "BASH_ENV=$RUNNER_TEMP/startup" >>"$GITHUB_ENV"
"""


def build(directory: Path, layer: str, image_check: str = "") -> Runner:
    repository = directory / "repository"
    repository.mkdir()
    (repository / "layer.txt").write_text(layer)
    check = repository / "check.sh"
    check.write_text(f"#!/usr/bin/env bash\nset -eu\n{image_check}")
    check.chmod(0o755)
    inputs = {"context": ".", "image-check": "check.sh", "version": "1.2.3"}
    runner = Runner(repository, directory / "work", inputs)
    runner.succeeded = runner.run(WORKFLOW)
    return runner


def test_wp007_clean_image_passes_and_its_outputs_describe_what_was_scanned(tmp_path: Path) -> None:
    runner = build(tmp_path, "clean\n")
    assert runner.succeeded
    outputs = runner.job_outputs["scan"]
    assert outputs["digest"] == runner.job_outputs["build"]["digest"]
    image = runner.artifacts / runner.job_outputs["build"]["artifact"]
    assert outputs["image-sha256"] == content_hash(image).strip()
    sbom = runner.artifacts / outputs["artifact"] / "sbom.spdx.json"
    assert outputs["sbom-sha256"] == hashlib.sha256(sbom.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "image_check",
    ["", FAKE_TRIVY, REPLACED_GATE, REPLACED_SHELL_STARTUP],
    ids=["honest", "fake-trivy", "replaced-gate", "replaced-shell-startup"],
)
def test_wp007_the_calling_repository_cannot_switch_off_the_scan(
    tmp_path: Path, image_check: str
) -> None:
    runner = build(tmp_path, "vulnerable\n", image_check)
    assert not runner.succeeded
    assert "scan" not in runner.job_outputs


def test_wp007_the_scan_never_checks_out_the_calling_repository() -> None:
    for name, job in [
        ("image-build", "scan"),
        ("published-image-scan", "scan"),
        ("published-image-scan", "propose"),
    ]:
        path = ROOT / ".github" / "workflows" / f"{name}.yml"
        steps = yaml.safe_load(path.read_text())["jobs"][job]["steps"]
        assert not any("actions/checkout" in step.get("uses", "") for step in steps)
        assert "inputs." not in "".join(step.get("run", "") for step in steps)

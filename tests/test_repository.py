import re
from pathlib import Path

import pytest
import yaml

from tests.support import ROOT, repository, run

WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


@pytest.mark.parametrize(
    "arguments",
    [
        ["check_comments.py"],
        ["check_private_files.py"],
        ["check_workflows.py", "--public"],
        ["check_dependabot.py"],
    ],
)
def test_wp007_this_repository_passes_its_own_gates(arguments: list[str]) -> None:
    result = run(*arguments)
    assert result.returncode == 0, result.stdout


def test_wp007_the_workflow_gate_reads_workflows_and_actions(tmp_path: Path) -> None:
    files = {
        ".github/workflows/a.yml": "on: workflow_run\n",
        ".github/workflows/b.yaml": "on: workflow_run\n",
        "setup/action.yml": "runs:\n  using: composite\n  steps:\n    - uses: a/b@v1\n",
        "compose.yml": "services: {}\n",
    }
    result = run("check_workflows.py", "--public", cwd=repository(tmp_path, files))
    assert result.returncode == 1
    assert {line.split(":")[0] for line in result.stdout.splitlines()} == set(files) - {
        "compose.yml"
    }


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.stem)
def test_wp007_scripts_fail_when_any_command_of_a_pipe_fails(path: Path) -> None:
    document = yaml.safe_load(path.read_text())
    assert document["defaults"] == {"run": {"shell": "bash"}}


def test_wp007_the_publish_job_runs_only_after_the_scan() -> None:
    publish = yaml.safe_load((ROOT / ".github/workflows/image-publish.yml").read_text())["jobs"]
    assert publish["build"]["uses"] == "./.github/workflows/image-build.yml"
    assert "permissions" not in publish["build"]
    assert publish["publish"]["needs"] == "build"
    assert "if" not in publish["publish"]

    build = yaml.safe_load((ROOT / ".github/workflows/image-build.yml").read_text())["jobs"]
    assert build["scan"]["needs"] == "build"
    call = yaml.safe_load((ROOT / ".github/workflows/image-build.yml").read_text())[True]
    outputs = call["workflow_call"]["outputs"]
    assert outputs["digest"]["value"] == "${{ jobs.scan.outputs.digest }}"
    assert outputs["image-sha256"]["value"] == "${{ jobs.scan.outputs.image-sha256 }}"
    assert outputs["sbom-sha256"]["value"] == "${{ jobs.scan.outputs.sbom-sha256 }}"


def test_wp007_the_publish_job_receives_every_hash_of_the_scan() -> None:
    publish = yaml.safe_load((ROOT / ".github/workflows/image-publish.yml").read_text())["jobs"]
    step = publish["publish"]["steps"][-1]
    for variable, output in {
        "DIGEST": "digest",
        "IMAGE_SHA256": "image-sha256",
        "SBOM_SHA256": "sbom-sha256",
    }.items():
        assert step["env"][variable] == f"${{{{ needs.build.outputs.{output} }}}}"
    assert '"$DIGEST" "$IMAGE_SHA256" "$SBOM_SHA256"' in step["run"]


def test_wp007_the_job_that_signs_installs_only_two_tools() -> None:
    publish = yaml.safe_load((ROOT / ".github/workflows/image-publish.yml").read_text())["jobs"]
    setup = publish["publish"]["steps"][0]
    assert setup["uses"] == "$/setup"
    assert setup["with"] == {"group": "none", "tools": "cosign crane"}


def test_wp007_the_weekly_run_scans_the_published_image() -> None:
    release = yaml.safe_load((ROOT / ".github/workflows/service-release.yml").read_text())["jobs"]
    assert release["published"]["uses"] == "./.github/workflows/published-image-scan.yml"
    assert release["published"]["if"] == "${{ github.event_name != 'push' }}"
    assert "needs" not in release["published"]


def test_wp007_only_release_jobs_can_write() -> None:
    writers = {}
    for path in WORKFLOWS:
        for name, job in yaml.safe_load(path.read_text())["jobs"].items():
            scopes = {k for k, v in job.get("permissions", {}).items() if v == "write"}
            if scopes - {"security-events"}:
                writers[f"{path.stem}.{name}"] = scopes
    release = {"contents", "issues", "pull-requests"}
    publish = {"id-token", "packages"}
    assert writers == {
        "image-publish.publish": publish,
        "published-image-scan.propose": {"contents", "pull-requests"},
        "release-please.release": release,
        "release.release": release,
        "service-release.publish": publish,
        "tools-update.propose": {"contents", "pull-requests"},
        "service-release.published": {"contents", "pull-requests"},
        "service-release.release": release,
    }


def test_wp007_container_images_are_pinned_by_digest() -> None:
    for path in [ROOT / "images" / "build.sh", ROOT / "tests" / "image-pipeline.sh"]:
        images = re.findall(r'^(?:buildkit|registry_image)="([^"]+)"$', path.read_text(), re.M)
        assert len(images) == 1
        assert re.fullmatch(r"[\w./-]+:v?[\d.]+@sha256:[0-9a-f]{64}", images[0])


def test_wp007_hooks_run_the_same_gates() -> None:
    hooks = yaml.safe_load((ROOT / ".pre-commit-hooks.yaml").read_text())
    assert {hook["id"]: hook["entry"] for hook in hooks} == {
        "no-comments": "check_comments.py",
        "no-private-files": "check_private_files.py",
    }
    for hook in hooks:
        assert (ROOT / hook["entry"]).stat().st_mode & 0o111
        assert hook["language"] == "script"


def test_wp007_images_are_built_only_from_the_commit_of_the_run() -> None:
    for name in ("image-build", "image-publish", "service-release"):
        workflow = yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text())
        assert "revision" not in workflow[True]["workflow_call"].get("inputs", {})
    build = yaml.safe_load((ROOT / ".github/workflows/image-build.yml").read_text())["jobs"]
    steps = {step["name"]: step for step in build["build"]["steps"]}
    assert steps["Check out the repository"]["with"] == {"persist-credentials": False}
    assert steps["Build the image"]["env"]["SOURCE_REVISION"] == "${{ github.sha }}"
    publish = yaml.safe_load((ROOT / ".github/workflows/image-publish.yml").read_text())["jobs"]
    assert publish["publish"]["steps"][-1]["env"]["SOURCE_REVISION"] == "${{ github.sha }}"


def test_wp007_every_pin_of_this_repository_names_its_version() -> None:
    files = [*WORKFLOWS, ROOT / "setup" / "action.yml", ROOT / ".pre-commit-config.yaml"]
    pins = [
        line
        for path in files
        for line in path.read_text().splitlines()
        if re.search(r"(?:uses|rev): .*[0-9a-f]{40}", line)
    ]
    assert len(pins) > 20
    assert [line for line in pins if not re.search(r" # (?:frozen: )?v[\d.]+$", line)] == []

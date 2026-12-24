import subprocess
from pathlib import Path

import pytest

from no_comments.registry import scan_file
from tests.support import repository, run

ACTION = "actions/checkout"
HOOKS = ".pre-commit-config.yaml"
OTHER = "a" * 40
WORKFLOW = ".github/workflows/a.yml"


@pytest.fixture
def tagged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    remote = tmp_path / "github" / ACTION
    git = ["git", "-C", str(remote), "-c", "user.name=a", "-c", "user.email=a@example.invalid"]
    git += [
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "commit.gpgSign=false",
        "-c",
        "tag.gpgSign=false",
    ]
    subprocess.run(["git", "init", "--quiet", str(remote)], check=True)
    subprocess.run([*git, "commit", "--quiet", "--allow-empty", "-m", "a"], check=True)
    subprocess.run([*git, "tag", "v1.2.3"], check=True)
    subprocess.run([*git, "tag", "--annotate", "v1.2.4", "-m", "a"], check=True)
    settings = tmp_path / "gitconfig"
    settings.write_text(f'[url "file://{tmp_path}/github/"]\n  insteadOf = https://github.com/\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    revision = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True)
    return revision.stdout.decode().strip()


def check(directory: Path, name: str, text: str) -> tuple[int, str]:
    result = run("check_pins.py", cwd=repository(directory / "caller", {name: text}))
    return result.returncode, result.stdout + result.stderr


def step(revision: str, version: str, action: str = ACTION) -> str:
    return f"jobs:\n  a:\n    steps:\n      - uses: {action}@{revision} # {version}\n"


def hook(revision: str, version: str, source: str = f"https://github.com/{ACTION}") -> str:
    return f"repos:\n  - repo: {source}\n    rev: {revision} # frozen: {version}\n"


@pytest.mark.parametrize("version", ["v1.2.3", "v1.2.4"])
def test_wp007_pins_of_the_tag_they_name_pass(tmp_path: Path, tagged: str, version: str) -> None:
    assert check(tmp_path / "a", WORKFLOW, step(tagged, version)) == (
        0,
        "pins: 1 checked, 0 finding(s)\n",
    )
    assert check(tmp_path / "b", WORKFLOW, step(tagged, version, f"{ACTION}/sub"))[0] == 0
    assert check(tmp_path / "c", "setup/action.yml", step(tagged, version))[0] == 0
    assert check(tmp_path / "d", HOOKS, hook(tagged, version))[0] == 0


@pytest.mark.parametrize("version", ["v1.2.3", "v1.2.4", "v9.9.9"])
def test_wp007_pins_of_another_commit_fail(tmp_path: Path, tagged: str, version: str) -> None:
    revision = tagged if version == "v9.9.9" else OTHER
    for number, (name, text) in enumerate(
        [(WORKFLOW, step(revision, version)), (HOOKS, hook(revision, version))]
    ):
        code, output = check(tmp_path / str(number), name, text)
        assert code == 1
        assert f"{version} of {ACTION} is" in output


def test_wp007_the_tag_of_a_hook_is_compared_as_written(tmp_path: Path, tagged: str) -> None:
    remote = tmp_path / "github" / ACTION
    subprocess.run(["git", "-C", str(remote), "tag", "2.0.0", tagged], check=True)
    assert check(tmp_path / "a", HOOKS, hook(tagged, "2.0.0"))[0] == 0
    assert check(tmp_path / "b", HOOKS, hook(tagged, "v2.0.0"))[0] == 1
    assert check(tmp_path / "c", HOOKS, hook(tagged, "1.2.3"))[0] == 1


def test_wp007_pins_that_cannot_be_checked_fail(tmp_path: Path, tagged: str) -> None:
    unknown = step(tagged, "v1.2.3", "actions/absent")
    assert check(tmp_path / "a", WORKFLOW, unknown)[0] == 2
    other_host = hook(tagged, "v1.2.3", "https://example.invalid/a/b")
    assert "belongs to no GitHub repository" in check(tmp_path / "b", HOOKS, other_host)[1]


@pytest.mark.parametrize(
    ("name", "line"),
    [
        (WORKFLOW, f"- uses: a/b@{OTHER} # v1.2.3"),
        (WORKFLOW, f"uses: a/b/c/d.yml@{OTHER}  # v1.2.3"),
        ("a/action.yml", f"- uses: a/b@{OTHER} # v1.2.3"),
        (HOOKS, f"rev: {OTHER} # frozen: v1.2.3"),
        (HOOKS, f"rev: {OTHER}  # frozen: v1.2.3"),
        (HOOKS, f"rev: {OTHER} # frozen: 1.2.3"),
    ],
)
def test_wp007_a_version_next_to_a_full_pin_is_not_a_comment(name: str, line: str) -> None:
    assert scan_file(Path(name), f"a:\n  {line}\n".encode()) == []


@pytest.mark.parametrize(
    ("name", "line"),
    [
        (WORKFLOW, f"- uses: a/b@{OTHER} # v1.2.3 because"),
        (WORKFLOW, f"- uses: a/b@{OTHER} # v1.2"),
        (WORKFLOW, f"- uses: a/b@{OTHER} # 1.2.3"),
        (WORKFLOW, f"- uses: a/b@{OTHER} # v1.2.3-rc1"),
        (WORKFLOW, f"- uses: a/b@{OTHER} # frozen: v1.2.3"),
        (WORKFLOW, f"- uses: a/b@{OTHER} #v1.2.3"),
        (WORKFLOW, f"- uses: a/b@{OTHER[1:]} # v1.2.3"),
        (WORKFLOW, "- uses: a/b@v1.2.3 # v1.2.3"),
        (WORKFLOW, f"- name: a/b@{OTHER} # v1.2.3"),
        (WORKFLOW, "# v1.2.3"),
        (WORKFLOW, f"run: |\n    uses: a/b@{OTHER} # v1.2.3"),
        (WORKFLOW, f"rev: {OTHER} # frozen: v1.2.3"),
        ("compose.yml", f"- uses: a/b@{OTHER} # v1.2.3"),
        ("a/.pre-commit-config.yaml", f"rev: {OTHER} # frozen: v1.2.3"),
        (HOOKS, f"rev: {OTHER} # v1.2.3"),
        (HOOKS, "rev: v1.2.3 # frozen: v1.2.3"),
        (HOOKS, f"rev: {OTHER} # frozen: v1.2.3 because"),
    ],
)
def test_wp007_any_other_comment_next_to_a_pin_fails(name: str, line: str) -> None:
    assert len(scan_file(Path(name), f"a:\n  {line}\n".encode())) == 1

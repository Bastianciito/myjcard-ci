from pathlib import Path

import pytest

from tests.support import repository, run


@pytest.mark.parametrize(
    "name",
    [
        "CLAUDE.md",
        "claude.md",
        "app/CLAUDE.md",
        "CLAUDE.local.md",
        ".claude/settings.json",
        "app/.claude/agents/a.md",
        "docs/architecture/README.md",
        "Docs/Architecture/spec/01.md",
        "app/docs/architecture/a.md",
        "docs/architecture",
        ".claude",
    ],
)
def test_wp007_private_files_fail_even_when_ignored(tmp_path: Path, name: str) -> None:
    files = {".gitignore": "CLAUDE.md\n.claude/\n", name: "x\n"}
    result = run("check_private_files.py", cwd=repository(tmp_path, files))
    assert result.returncode == 1
    assert result.stdout.startswith(f"{name}: ")


def test_wp007_public_files_pass(tmp_path: Path) -> None:
    files = {"docs/usage.md": "x\n", "architecture/a.md": "x\n", "docs/my-architecture/a.md": "x\n"}
    assert run("check_private_files.py", cwd=repository(tmp_path, files)).returncode == 0


def test_wp007_untracked_local_guides_pass(tmp_path: Path) -> None:
    root = repository(tmp_path, {"CLAUDE.md": "x\n"}, tracked=False)
    assert run("check_private_files.py", cwd=root).returncode == 0

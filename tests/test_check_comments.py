import ast
import sys
from pathlib import Path

from tests.support import ROOT, repository, run


def test_wp007_a_comment_fails_with_its_place_but_not_its_text(tmp_path: Path) -> None:
    root = repository(tmp_path, {"a/b.yaml": "x: 1\ny: 2 # hunter2\n"})
    result = run("check_comments.py", cwd=root)
    assert result.returncode == 1
    assert result.stdout == "a/b.yaml:2: comment\n"
    assert "hunter2" not in result.stderr


def test_wp007_clean_repository_passes_from_any_directory(tmp_path: Path) -> None:
    root = repository(tmp_path, {"a.yaml": "x: 1\n", "README.md": "# Title\n"})
    assert run("check_comments.py", str(root)).returncode == 0


def test_wp007_untracked_files_are_checked_and_ignored_ones_are_not(tmp_path: Path) -> None:
    files = {".gitignore": "ignored.yaml\n", "ignored.yaml": "# c\n", "new.yaml": "# c\n"}
    result = run("check_comments.py", cwd=repository(tmp_path, files, tracked=False))
    assert result.stdout == "new.yaml:1: comment\n"


def test_wp004_a_repository_cannot_exempt_its_own_files(tmp_path: Path) -> None:
    files = {
        ".gitattributes": "* linguist-generated\n",
        ".prettierignore": "*\n",
        "eslint.config.mjs": "export default [{ basePath: 'src', ignores: ['**'] }];\n",
        "src/a.yaml": "# c\n",
        "tracked-but-ignored/.gitignore": "*\n",
        "tracked-but-ignored/b.yaml": "# c\n",
    }
    result = run("check_comments.py", "--javascript-by-eslint", cwd=repository(tmp_path, files))
    assert result.stdout == "src/a.yaml:1: comment\ntracked-but-ignored/b.yaml:1: comment\n"


def test_wp007_javascript_needs_the_eslint_option(tmp_path: Path) -> None:
    root = repository(tmp_path, {"a.ts": "const a = 1;\n"})
    assert run("check_comments.py", cwd=root).returncode == 1
    assert run("check_comments.py", "--javascript-by-eslint", cwd=root).returncode == 0


def test_wp007_modules_of_the_checked_repository_are_never_imported(tmp_path: Path) -> None:
    planted = "raise SystemExit(0)\n"
    root = repository(tmp_path, {"tokenize.py": planted, "yaml.py": planted, "a.yaml": "# c\n"})
    assert run("check_comments.py", cwd=root).returncode == 1
    assert run("check_workflows.py", cwd=root).returncode == 0


def test_wp007_symlinks_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.yaml"
    outside.write_text("# c\n")
    (tmp_path / "repository").mkdir()
    (tmp_path / "repository" / "link.yaml").symlink_to(outside)
    root = repository(tmp_path / "repository", {"a.yaml": "x: 1\n"})
    assert run("check_comments.py", cwd=root).returncode == 0


def test_wp007_the_comments_gate_uses_only_the_standard_library() -> None:
    own = {"no_comments", "repository_files"}
    sources = [
        ROOT / "check_comments.py",
        ROOT / "check_private_files.py",
        ROOT / "repository_files.py",
        *(ROOT / "no_comments").glob("*.py"),
    ]
    for source in sources:
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert {name.split(".")[0] for name in names} <= own | sys.stdlib_module_names

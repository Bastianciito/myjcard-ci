import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def repository(directory: Path, files: dict[str, str], *, tracked: bool = True) -> Path:
    subprocess.run(["git", "init", "--quiet", str(directory)], check=True)
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if tracked:
        subprocess.run(["git", "-C", str(directory), "add", "--force", "."], check=True)
    return directory


def run(script: str, *arguments: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / script), *arguments],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )

import os
import subprocess
from pathlib import Path

import pytest

from tests.support import ROOT

TOOLS = {
    "apt-get": "exit 0",
    "dpkg-query": """
case "$4" in
  base) echo "installed 5" ;;
  removed) echo "config-files 5" ;;
  *) exit 1 ;;
esac""",
    "apt-cache": """
case "$1 $2 $3" in
  "policy missing "*) ;;
  "policy none "*) printf 'none:\\n  Installed: 1\\n  Candidate: (none)\\n' ;;
  "policy "*) printf '%s:\\n  Installed: 1\\n  Candidate: 7\\n  Version table:\\n' "$2" ;;
  "show --no-all-versions renamed=7") printf 'Source: other (2)\\nVersion: 7\\n' ;;
  *) printf 'Package: a\\nSource: a\\nVersion: 7\\n' ;;
esac""",
    "dpkg": '[ "$1 $3" = "--compare-versions ge" ] && [ "$2" -ge "$4" ]',
}


@pytest.fixture
def path(tmp_path: Path) -> str:
    for name, script in TOOLS.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / name).chmod(0o755)
    return f"{tmp_path}:{os.environ['PATH']}"


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (("base", "-", "5"), "base|5|7|no|yes|yes|no"),
        (("base", "-", "6"), "base|6|7|no|no|yes|no"),
        (("base", "-", "8"), "base|8|7|no|no|no|no"),
        (("removed", "-", "5"), "removed|5|7|no|no|yes|no"),
        (("absent", "6", "-"), "absent|-|7|yes|no|no|no"),
        (("absent", "6", "6"), "absent|6|7|yes|no|yes|yes"),
        (("absent", "6", "7"), "absent|7|7|yes|no|yes|no"),
        (("absent", "8", "7"), "absent|7|7|no|no|yes|yes"),
        (("renamed", "6", "2"), "renamed|2|7|yes|no|yes|no"),
        (("renamed", "6", "3"), "renamed|3|7|yes|no|no|no"),
        (("none", "1", "2"), "none|2||no|no|no|no"),
        (("missing", "1", "2"), "missing|2||no|no|no|no"),
    ],
)
def test_wp007_versions_are_compared_inside_the_base(
    path: str, arguments: tuple[str, ...], expected: str
) -> None:
    script = (ROOT / "images" / "package-versions.sh").read_text()
    result = subprocess.run(
        ["sh", "-c", script, "sh", *arguments, *arguments],
        env={"PATH": path},
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout == f"{expected}\n" * 2

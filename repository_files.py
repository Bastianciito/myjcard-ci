import subprocess
from pathlib import Path


def listed_files(root: Path, *options: str) -> list[str]:
    listing = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), "ls-files", "-z", *options],  # noqa: S607
        check=True,
        capture_output=True,
    )
    return sorted({name for name in listing.stdout.decode().split("\0") if name})

#!/usr/bin/env python3
import hashlib
import json
import sys
from pathlib import Path


class ContentError(Exception):
    pass


def regular_files(root: Path) -> list[str]:
    files = []
    for path in [root, *root.rglob("*")]:
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ContentError(f"{path.name} is not a regular file")
        if path.is_file():
            files.append(path.relative_to(root).as_posix())
    if not files:
        raise ContentError("there are no files")
    return sorted(files)


def content_hash(root: Path) -> str:
    combined = hashlib.sha256()
    for name in regular_files(root):
        with (root / name).open("rb") as content:
            file_hash = hashlib.file_digest(content, "sha256").hexdigest()
        combined.update(f"{file_hash} {json.dumps(name)}\n".encode())
    return combined.hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        sys.stderr.write("usage: images/content_hash.py DIRECTORY\n")
        return 2
    try:
        result = content_hash(Path(sys.argv[1]))
    except (ContentError, OSError) as error:
        sys.stderr.write(f"content-hash: {error}\n")
        return 1
    sys.stdout.write(f"{result}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

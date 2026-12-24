#!/usr/bin/env python3
import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tarfile
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any

MANIFEST = Path(__file__).resolve().parent / "tools.json"
MACHINES = {"amd64": "x86_64", "aarch64": "arm64"}
TIMEOUT_SECONDS = 300


class InstallError(Exception):
    pass


def current_platform() -> str:
    machine = platform.machine().lower()
    return f"{platform.system().lower()}-{MACHINES.get(machine, machine)}"


def download(url: str) -> bytes:
    https_only = ["--proto", "=https", "--proto-redir", "=https"]
    options = ["--fail", "--silent", "--show-error", "--location", "--retry", "5", "--max-time"]
    result = subprocess.run(  # noqa: S603
        ["curl", *https_only, *options, str(TIMEOUT_SECONDS), "--", url],  # noqa: S607
        check=False,
        stdout=subprocess.PIPE,
    )
    if result.returncode:
        raise InstallError(f"cannot download {url}")
    return result.stdout


def extract(archive: bytes, url: str, binary: str) -> bytes:
    if url.endswith(".zip"):
        with zipfile.ZipFile(BytesIO(archive)) as opened_zip:
            return opened_zip.read(binary)
    with tarfile.open(fileobj=BytesIO(archive)) as opened_tar:
        for member in opened_tar:
            if member.isfile() and PurePosixPath(member.name).name == binary:
                content = opened_tar.extractfile(member)
                if content is not None:
                    return content.read()
    raise InstallError(f"{binary} is missing in {url}")


def install(name: str, directory: Path, manifest: dict[str, Any], target: str) -> None:
    if name not in manifest:
        raise InstallError(f"unknown tool: {name}")
    tool = manifest[name]
    asset = tool["assets"].get(target)
    if asset is None:
        raise InstallError(f"{name} has no release pinned for {target}")
    url = asset["url"].replace("{tag}", asset["tag"])
    url = url.replace("{version}", asset["tag"].removeprefix("v"))
    content = download(url)
    digest = hashlib.sha256(content).hexdigest()
    if digest != asset["sha256"]:
        raise InstallError(f"{name}: expected sha256 {asset['sha256']}, got {digest}")
    if "binary" in tool:
        content = extract(content, url, tool["binary"])
    directory.mkdir(parents=True, exist_ok=True)
    partial = directory / f".{name}.partial"
    partial.write_bytes(content)
    partial.chmod(0o755)
    partial.replace(directory / name)


def main() -> int:
    parser = argparse.ArgumentParser(description="Install pinned tools after checking their hash.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("tools", nargs="+")
    arguments = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    try:
        for name in arguments.tools:
            install(name, arguments.directory, manifest, current_platform())
            sys.stderr.write(f"installed {name}\n")
    except InstallError as error:
        sys.stderr.write(f"install-tools: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

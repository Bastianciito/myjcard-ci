import hashlib
import io
import json
import re
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

import install_tools
from install_tools import MANIFEST, InstallError, install

BINARY = b"#!/bin/sh\necho tool\n"


def tar_archive() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo("release/tool")
        member.size = len(BINARY)
        archive.addfile(member, io.BytesIO(BINARY))
    return buffer.getvalue()


def zip_archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("tool", BINARY)
    return buffer.getvalue()


def manifest(content: bytes, name: str, **options: str) -> dict[str, Any]:
    asset = {
        "tag": "v1.2.3",
        "url": f"https://example.invalid/{{tag}}/{{version}}/{name}",
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    return {"tool": {"assets": {"linux-x86_64": asset}, **options}}


@pytest.mark.parametrize(
    ("content", "name", "options"),
    [
        (tar_archive(), "tool.tar.gz", {"binary": "tool"}),
        (zip_archive(), "tool.zip", {"binary": "tool"}),
        (BINARY, "tool", {}),
    ],
)
def test_wp007_tools_are_installed_from_each_archive_type(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    content: bytes,
    name: str,
    options: dict[str, str],
) -> None:
    urls = []

    def download(url: str) -> bytes:
        urls.append(url)
        return content

    monkeypatch.setattr(install_tools, "download", download)
    install("tool", tmp_path, manifest(content, name, **options), "linux-x86_64")
    assert (tmp_path / "tool").read_bytes() == BINARY
    assert (tmp_path / "tool").stat().st_mode & 0o777 == 0o755
    assert urls == [f"https://example.invalid/v1.2.3/1.2.3/{name}"]


def test_wp007_tool_with_another_hash_is_not_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(install_tools, "download", lambda _: b"tampered")
    with pytest.raises(InstallError, match="expected sha256"):
        install("tool", tmp_path, manifest(BINARY, "tool"), "linux-x86_64")
    assert list(tmp_path.iterdir()) == []


def test_wp007_unknown_tools_and_platforms_fail(tmp_path: Path) -> None:
    with pytest.raises(InstallError, match="unknown tool"):
        install("other", tmp_path, manifest(BINARY, "tool"), "linux-x86_64")
    with pytest.raises(InstallError, match="no release pinned"):
        install("tool", tmp_path, manifest(BINARY, "tool"), "plan9-mips")


def test_wp007_every_tool_is_pinned_by_hash_for_the_runner_and_the_laptop() -> None:
    for name, tool in json.loads(MANIFEST.read_text()).items():
        assert {"linux-x86_64", "darwin-arm64"} <= tool["assets"].keys(), name
        assert len({asset["tag"] for asset in tool["assets"].values()}) == 1, name
        for asset in tool["assets"].values():
            assert asset["url"].startswith("https://"), name
            assert re.fullmatch(r"[0-9a-f]{64}", asset["sha256"]), name

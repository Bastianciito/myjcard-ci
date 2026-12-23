import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.support import ROOT

MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"


def store(layout: Path, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    blobs = layout / "blobs" / "sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    (blobs / digest).write_bytes(content)
    return f"sha256:{digest}"


def layout_with(layout: Path, *, media_type: str = MANIFEST_TYPE, **layer: Any) -> tuple[str, str]:
    layer_digest = store(layout, b"layer")
    manifest = {
        "mediaType": media_type,
        "config": {"digest": store(layout, b"{}")},
        "layers": [{"digest": layer_digest, **layer}],
    }
    digest = store(layout, json.dumps(manifest).encode())
    (layout / "index.json").write_text(json.dumps({"manifests": [{"digest": digest}]}))
    return digest, layer_digest


def verify(layout: Path, *expected: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(ROOT / "images" / "digest.py"), str(layout), *expected]
    return subprocess.run(command, check=False, capture_output=True, text=True)


def test_wp007_the_digest_of_a_complete_image_is_printed(tmp_path: Path) -> None:
    digest, _ = layout_with(tmp_path)
    assert verify(tmp_path).stdout == f"{digest}\n"
    assert verify(tmp_path, digest).returncode == 0


def test_wp007_another_digest_fails(tmp_path: Path) -> None:
    layout_with(tmp_path)
    result = verify(tmp_path, f"sha256:{'0' * 64}")
    assert result.returncode == 1
    assert result.stdout == ""
    assert verify(tmp_path, "").returncode == 1


def test_wp007_a_replaced_layer_fails(tmp_path: Path) -> None:
    _, layer = layout_with(tmp_path)
    (tmp_path / "blobs" / "sha256" / layer.removeprefix("sha256:")).write_bytes(b"clean")
    assert "does not match its digest" in verify(tmp_path).stderr


def test_wp007_a_missing_or_external_layer_fails(tmp_path: Path) -> None:
    _, layer = layout_with(tmp_path)
    (tmp_path / "blobs" / "sha256" / layer.removeprefix("sha256:")).unlink()
    assert "is missing" in verify(tmp_path).stderr
    layout_with(tmp_path / "external", urls=["https://example.invalid/layer"])
    assert "outside the image" in verify(tmp_path / "external").stderr


def test_wp007_image_indexes_fail(tmp_path: Path) -> None:
    layout_with(tmp_path, media_type="application/vnd.oci.image.index.v1+json")
    assert "single-platform" in verify(tmp_path).stderr

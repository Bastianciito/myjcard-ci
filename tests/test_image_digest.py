import gzip
import hashlib
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.support import ROOT

MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
LAYER_TYPE = "application/vnd.oci.image.layer.v1.tar"


def sha256(content: bytes) -> str:
    return f"sha256:{hashlib.sha256(content).hexdigest()}"


def store(layout: Path, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    blobs = layout / "blobs" / "sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    (blobs / digest).write_bytes(content)
    return f"sha256:{digest}"


def layout_with(
    layout: Path,
    *,
    index: dict[str, Any] | None = None,
    manifest: dict[str, Any] | None = None,
    content: bytes = b"layer",
    diff_ids: list[str] | None = None,
    **layer: Any,
) -> tuple[str, str]:
    layer_digest = store(layout, content)
    config = {"rootfs": {"diff_ids": [sha256(b"layer")] if diff_ids is None else diff_ids}}
    document = {
        "mediaType": MANIFEST_TYPE,
        "config": {"digest": store(layout, json.dumps(config).encode())},
        "layers": [{"mediaType": LAYER_TYPE, "digest": layer_digest, **layer}],
        **(manifest or {}),
    }
    digest = store(layout, json.dumps(document).encode())
    entry = {"mediaType": MANIFEST_TYPE, "digest": digest, **(index or {})}
    (layout / "index.json").write_text(json.dumps({"manifests": [entry]}))
    return digest, layer_digest


def verify(layout: Path, *expected: str) -> subprocess.CompletedProcess[str]:
    return run_script("digest.py", str(layout), *expected)


def content_hash(directory: Path) -> str:
    return run_script("content_hash.py", str(directory)).stdout


def run_script(name: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(ROOT / "images" / name), *arguments]
    return subprocess.run(command, check=False, capture_output=True, text=True)


def raw_layout(layout: Path, *, index: str = "", manifest: str = "", config: str = "") -> None:
    layer = store(layout, b"layer")
    rootfs = f'{{"rootfs": {{"diff_ids": ["{layer}"]}}{config}}}'
    digest = store(
        layout,
        f"""{{"mediaType": "{MANIFEST_TYPE}",
        "config": {{"digest": "{store(layout, rootfs.encode())}"}},
        "layers": [{{"mediaType": "{LAYER_TYPE}", "digest": "{layer}"}}]{manifest}}}""".encode(),
    )
    entry = f'"mediaType": "{MANIFEST_TYPE}", "digest": "{digest}"'
    (layout / "index.json").write_text(f'{{"manifests": [{{{entry}{index}}}]}}')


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
    other = {"mediaType": "application/vnd.oci.image.index.v1+json"}
    layout_with(tmp_path, index=other, manifest=other)
    assert "single-platform" in verify(tmp_path).stderr


@pytest.mark.parametrize("name", ["layers", "Layers", "LAYERS", "layer\u017f", "layer\\u017f"])
def test_wp007_a_manifest_that_names_its_layers_twice_fails(tmp_path: Path, name: str) -> None:
    raw_layout(tmp_path, manifest=f', "{name}": []')
    assert "repeats a key" in verify(tmp_path).stderr


@pytest.mark.parametrize(
    "document",
    [
        {"index": ', "Digest": "sha256:0"'},
        {"index": ', "annotations": {"a": "", "A": ""}'},
        {"manifest": ', "annotations": {"a": [{"b": 1, "B": 2}]}'},
        {"config": ', "RootFS": {}'},
        {"config": ', "config": {"Labels": {"a": "", "A": ""}}'},
    ],
)
def test_wp007_ambiguous_keys_fail_at_any_depth(tmp_path: Path, document: dict[str, str]) -> None:
    raw_layout(tmp_path, **document)
    assert "repeats a key" in verify(tmp_path).stderr


def test_wp007_unambiguous_documents_pass(tmp_path: Path) -> None:
    raw_layout(
        tmp_path,
        index=', "annotations": {"a": ""}',
        config=', "config": {"Env": []}, "history": [{"a": 1}, {"a": 2}]',
    )
    assert verify(tmp_path).returncode == 0


def test_wp007_external_layers_fail_whatever_the_case_of_the_key(tmp_path: Path) -> None:
    layout_with(tmp_path, URLs=["https://example.invalid/layer"])
    assert "outside the image" in verify(tmp_path).stderr


def test_wp007_files_that_the_image_does_not_use_fail(tmp_path: Path) -> None:
    layout_with(tmp_path)
    (tmp_path / "oci-layout").write_text("{}")
    (tmp_path / "ingest").mkdir()
    assert verify(tmp_path).returncode == 0
    store(tmp_path, b"unused")
    assert "does not use" in verify(tmp_path).stderr


@pytest.mark.parametrize("target", ["file", "directory", "pipe"])
def test_wp007_links_and_special_files_fail(tmp_path: Path, target: str) -> None:
    layout = tmp_path / "layout"
    layout_with(layout)
    if target == "pipe":
        os.mkfifo(layout / "oci-layout")
    else:
        source = layout / ("index.json" if target == "file" else "blobs")
        source.rename(tmp_path / "moved")
        source.symlink_to(tmp_path / "moved")
    assert "not a regular file" in verify(layout).stderr
    assert content_hash(layout) == ""


def test_wp007_the_content_hash_covers_every_path_and_byte(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("1")
    (tmp_path / "b").write_text("2")
    seen = {content_hash(tmp_path)}
    assert content_hash(tmp_path) in seen
    (tmp_path / "a").write_text("3")
    seen.add(content_hash(tmp_path))
    (tmp_path / "a").rename(tmp_path / "c")
    seen.add(content_hash(tmp_path))
    (tmp_path / ".hidden").write_text("")
    seen.add(content_hash(tmp_path))
    assert len(seen) == 4
    assert "" not in seen


def test_wp007_an_empty_directory_has_no_content_hash(tmp_path: Path) -> None:
    assert content_hash(tmp_path) == ""


def test_wp007_an_image_that_the_index_calls_something_else_fails(tmp_path: Path) -> None:
    layout_with(tmp_path, index={"mediaType": "application/vnd.oci.image.index.v1+json"})
    assert "disagree about the media type" in verify(tmp_path).stderr


@pytest.mark.parametrize("name", ["manifests", "Manifests", "manife\u017ft\u017f"])
def test_wp007_an_image_that_is_also_an_index_fails(tmp_path: Path, name: str) -> None:
    layout_with(tmp_path, manifest={name: []})
    assert "is also an index" in verify(tmp_path).stderr


def test_wp007_a_layer_that_the_config_calls_something_else_fails(tmp_path: Path) -> None:
    layout_with(tmp_path, diff_ids=[sha256(b"clean")])
    assert "is not the one of the config" in verify(tmp_path).stderr


@pytest.mark.parametrize("diff_ids", [[], [sha256(b"layer")] * 2])
def test_wp007_a_config_with_another_number_of_layers_fails(
    tmp_path: Path, diff_ids: list[str]
) -> None:
    layout_with(tmp_path, diff_ids=diff_ids)
    assert "another number of layers" in verify(tmp_path).stderr


def test_wp007_compressed_layers_are_checked_unpacked(tmp_path: Path) -> None:
    compressed: dict[str, Any] = {
        "content": gzip.compress(b"layer"),
        "mediaType": f"{LAYER_TYPE}+gzip",
    }
    layout_with(tmp_path / "good", **compressed)
    assert verify(tmp_path / "good").returncode == 0
    layout_with(tmp_path / "bad", **compressed, diff_ids=[sha256(gzip.compress(b"layer"))])
    assert "is not the one of the config" in verify(tmp_path / "bad").stderr


@pytest.mark.parametrize(
    ("content", "suffix"),
    [
        (gzip.compress(b"layer"), ""),
        (b"layer", "+gzip"),
        (b"\x28\xb5\x2f\xfdlayer", ""),
        (b"layer", "+zstd"),
        (gzip.compress(b"layer")[:-9], "+gzip"),
        (b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03broken", "+gzip"),
    ],
)
def test_wp007_layers_that_cannot_be_unpacked_as_declared_fail(
    tmp_path: Path, content: bytes, suffix: str
) -> None:
    diff_ids = [sha256(content)] if not suffix else None
    layout_with(tmp_path, content=content, mediaType=f"{LAYER_TYPE}{suffix}", diff_ids=diff_ids)
    result = verify(tmp_path)
    assert result.returncode == 1
    assert result.stderr.startswith("image-digest: ")


def test_wp007_the_unpacked_size_is_bounded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "images"))
    digest = importlib.import_module("digest")
    content = b"\0" * 5000
    layout_with(
        tmp_path,
        content=gzip.compress(content),
        mediaType=f"{LAYER_TYPE}+gzip",
        diff_ids=[sha256(content)],
    )
    assert digest.verified_digest(tmp_path)
    monkeypatch.setattr(digest, "MAXIMUM_UNPACKED_BYTES", 4999)
    with pytest.raises(digest.LayoutError, match="too large"):
        digest.verified_digest(tmp_path)

#!/usr/bin/env python3
import argparse
import gzip
import hashlib
import json
import re
import sys
import zlib
from pathlib import Path
from typing import IO, Any

from content_hash import ContentError, regular_files

DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
LAYER_IS_GZIP = {
    "application/vnd.oci.image.layer.v1.tar": False,
    "application/vnd.oci.image.layer.v1.tar+gzip": True,
    "application/vnd.docker.image.rootfs.diff.tar": False,
    "application/vnd.docker.image.rootfs.diff.tar.gzip": True,
}
GZIP_MAGIC = b"\x1f\x8b"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
MAXIMUM_UNPACKED_BYTES = 4 << 30
CHUNK_BYTES = 1 << 20
LAYOUT_FILES = {"index.json", "oci-layout"}


class LayoutError(Exception):
    pass


def verified_digest(layout: Path) -> str:
    files = set(regular_files(layout))
    manifests = unambiguous_json(layout / "index.json")["manifests"]
    if len(manifests) != 1:
        raise LayoutError("the layout must hold exactly one image")
    entry = manifests[0]
    digest = str(entry["digest"])
    manifest = unambiguous_json(verified_blob(layout, digest))
    if manifest.get("mediaType") not in MANIFEST_TYPES:
        raise LayoutError("the layout must hold a single-platform image")
    if entry.get("mediaType") != manifest["mediaType"]:
        raise LayoutError("the index and the image disagree about the media type")
    if any(key.casefold() == "manifests" for key in manifest):
        raise LayoutError("the image is also an index")
    config, layers = manifest["config"], manifest["layers"]
    blobs = [verified_descriptor(layout, descriptor) for descriptor in [config, *layers]]
    verify_layer_contents(unambiguous_json(blobs[0]), layers, blobs[1:])
    referenced = {blob.relative_to(layout).as_posix() for blob in blobs}
    if files - referenced - LAYOUT_FILES - {blob_path(digest).as_posix()}:
        raise LayoutError("the layout holds a file that the image does not use")
    return digest


def verify_layer_contents(
    config: dict[str, Any], layers: list[dict[str, Any]], blobs: list[Path]
) -> None:
    expected = config["rootfs"]["diff_ids"]
    if len(expected) != len(layers):
        raise LayoutError("the image config lists another number of layers")
    remaining = MAXIMUM_UNPACKED_BYTES
    for diff_id, layer, blob in zip(expected, layers, blobs, strict=True):
        actual, size = unpacked_digest(blob, str(layer["mediaType"]), remaining)
        remaining -= size
        if actual != diff_id:
            raise LayoutError(f"the content of {layer['digest']} is not the one of the config")


def unpacked_digest(blob: Path, media_type: str, limit: int) -> tuple[str, int]:
    if media_type not in LAYER_IS_GZIP:
        raise LayoutError(f"layers of type {media_type} are not supported")
    with blob.open("rb") as content:
        start = content.read(len(ZSTD_MAGIC))
        content.seek(0)
        if start.startswith(GZIP_MAGIC) != LAYER_IS_GZIP[media_type] or start == ZSTD_MAGIC:
            raise LayoutError("a layer is not compressed as it declares")
        if not LAYER_IS_GZIP[media_type]:
            return bounded_digest(content, limit)
        with gzip.open(content) as unpacked:
            return bounded_digest(unpacked, limit)


def bounded_digest(content: IO[bytes] | gzip.GzipFile, limit: int) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    while chunk := content.read(CHUNK_BYTES):
        size += len(chunk)
        if size > limit:
            raise LayoutError("the unpacked image is too large")
        digest.update(chunk)
    return f"sha256:{digest.hexdigest()}", size


def unambiguous_json(file: Path) -> dict[str, Any]:
    document = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=unambiguous_object)
    if not isinstance(document, dict):
        raise LayoutError("a JSON document is not an object")
    return document


def unambiguous_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({key.casefold() for key, _ in pairs}) != len(pairs):
        raise LayoutError("a JSON object repeats a key, ignoring case")
    return dict(pairs)


def verified_descriptor(layout: Path, descriptor: dict[str, Any]) -> Path:
    if any(key.casefold() == "urls" and value for key, value in descriptor.items()):
        raise LayoutError("a layer is stored outside the image")
    return verified_blob(layout, str(descriptor["digest"]))


def blob_path(digest: str) -> Path:
    match = DIGEST.fullmatch(digest)
    if match is None:
        raise LayoutError("a digest is not a sha256")
    return Path("blobs") / "sha256" / match[1]


def verified_blob(layout: Path, digest: str) -> Path:
    blob = layout / blob_path(digest)
    if not blob.is_file():
        raise LayoutError(f"{digest} is missing")
    with blob.open("rb") as content:
        actual = hashlib.file_digest(content, "sha256").hexdigest()
    if f"sha256:{actual}" != digest:
        raise LayoutError(f"the content of {digest} does not match its digest")
    return blob


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an image layout and print its digest.")
    parser.add_argument("layout", type=Path)
    parser.add_argument("expected", nargs="?")
    arguments = parser.parse_args()
    try:
        digest = verified_digest(arguments.layout)
        if arguments.expected is not None and digest != arguments.expected:
            raise LayoutError(f"expected {arguments.expected}, got {digest}")
    except (
        AttributeError,
        ContentError,
        EOFError,
        KeyError,
        LayoutError,
        OSError,
        TypeError,
        ValueError,
        zlib.error,
    ) as error:
        sys.stderr.write(f"image-digest: {error}\n")
        return 1
    sys.stdout.write(f"{digest}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

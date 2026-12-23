#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from content_hash import ContentError, regular_files

DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
LAYOUT_FILES = {"index.json", "oci-layout"}


class LayoutError(Exception):
    pass


def verified_digest(layout: Path) -> str:
    files = set(regular_files(layout))
    manifests = unambiguous_json(layout / "index.json")["manifests"]
    if len(manifests) != 1:
        raise LayoutError("the layout must hold exactly one image")
    digest = str(manifests[0]["digest"])
    manifest = unambiguous_json(verified_blob(layout, digest))
    if manifest.get("mediaType") not in MANIFEST_TYPES:
        raise LayoutError("the layout must hold a single-platform image")
    config, layers = manifest["config"], manifest["layers"]
    blobs = [verified_descriptor(layout, descriptor) for descriptor in [config, *layers]]
    unambiguous_json(blobs[0])
    referenced = {blob.relative_to(layout).as_posix() for blob in blobs}
    if files - referenced - LAYOUT_FILES - {blob_path(digest).as_posix()}:
        raise LayoutError("the layout holds a file that the image does not use")
    return digest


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
        LayoutError,
        ContentError,
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
    ) as error:
        sys.stderr.write(f"image-digest: {error}\n")
        return 1
    sys.stdout.write(f"{digest}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

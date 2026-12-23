#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
CHUNK_BYTES = 1 << 20


class LayoutError(Exception):
    pass


def verified_digest(layout: Path) -> str:
    manifests = json.loads((layout / "index.json").read_text())["manifests"]
    if len(manifests) != 1:
        raise LayoutError("the layout must hold exactly one image")
    digest = str(manifests[0]["digest"])
    manifest = json.loads(verified_blob(layout, digest).read_text())
    if manifest.get("mediaType") not in MANIFEST_TYPES:
        raise LayoutError("the layout must hold a single-platform image")
    for descriptor in [manifest["config"], *manifest["layers"]]:
        verify_descriptor(layout, descriptor)
    return digest


def verify_descriptor(layout: Path, descriptor: dict[str, Any]) -> None:
    if descriptor.get("urls"):
        raise LayoutError("a layer is stored outside the image")
    verified_blob(layout, str(descriptor["digest"]))


def verified_blob(layout: Path, digest: str) -> Path:
    match = DIGEST.fullmatch(digest)
    if match is None:
        raise LayoutError("a digest is not a sha256")
    blob = layout / "blobs" / "sha256" / match[1]
    if not blob.is_file() or blob.is_symlink():
        raise LayoutError(f"{digest} is missing")
    actual = hashlib.sha256()
    with blob.open("rb") as content:
        while chunk := content.read(CHUNK_BYTES):
            actual.update(chunk)
    if actual.hexdigest() != match[1]:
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
    except (LayoutError, KeyError, TypeError, ValueError, OSError) as error:
        sys.stderr.write(f"image-digest: {error}\n")
        return 1
    sys.stdout.write(f"{digest}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

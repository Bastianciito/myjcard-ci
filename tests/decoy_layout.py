import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any


def write_decoy(source: Path, clean: Path, scanned: Path, swapped: Path) -> None:
    shutil.copytree(source, swapped)
    index = read(swapped / "index.json")
    manifest = read(blob(swapped, index["manifests"][0]["digest"]))
    real_layers = manifest["layers"]
    decoy = add_blob(swapped, b"decoy")
    manifest["layers"] = [{**real_layers[0], **decoy}] * len(real_layers)
    manifest["Layers"] = real_layers
    index["manifests"][0] |= add_blob(swapped, json.dumps(manifest).encode())
    (swapped / "index.json").write_text(json.dumps(index))

    shutil.copytree(swapped, scanned)
    clean_index = read(clean / "index.json")
    clean_manifest = read(blob(clean, clean_index["manifests"][0]["digest"]))
    clean_layer = blob(clean, clean_manifest["layers"][0]["digest"])
    for layer in real_layers:
        replaced = blob(scanned, layer["digest"])
        replaced.unlink()
        shutil.copy(clean_layer, replaced)


def read(file: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(file.read_text())
    return document


def blob(layout: Path, digest: str) -> Path:
    return layout / "blobs" / "sha256" / digest.removeprefix("sha256:")


def add_blob(layout: Path, content: bytes) -> dict[str, Any]:
    digest = f"sha256:{hashlib.sha256(content).hexdigest()}"
    blob(layout, digest).write_bytes(content)
    return {"digest": digest, "size": len(content)}


if __name__ == "__main__":
    write_decoy(*(Path(argument) for argument in sys.argv[1:5]))

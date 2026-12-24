#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from image_references import (
    DIGEST,
    SCHEME,
    UnreadableError,
    declared,
    image_files,
    read_image,
    written,
)

MINIMUM_AGE = timedelta(days=7)
EXCEPTIONS = ".github/image-exceptions.json"
INDEPENDENT_CLOCKS = {"Tlog", "TimestampAuthority"}
EVIDENCE = re.compile(r"https://\S+")
DECISION = re.compile(r"[A-Z]{2,}-\d+")


class AgeError(Exception):
    pass


def run(*command: str) -> str:
    result = subprocess.run(command, check=False, capture_output=True, text=True)  # noqa: S603
    if result.returncode:
        reason = result.stderr.strip().splitlines() or ["no answer"]
        raise AgeError(reason[-1])
    return result.stdout


def external_images(root: Path, own: str) -> tuple[dict[str, str], list[str]]:
    found: dict[str, str] = {}
    unreadable: list[str] = []
    for name, text in image_files(root):
        references = list(written(text))
        try:
            references += declared(name, text)
        except UnreadableError as error:
            unreadable.append(str(error))
        for reference in references:
            written_name = SCHEME.sub("", reference.text, count=1)
            image = read_image(written_name)
            is_own = written_name.lower().startswith(f"ghcr.io/{own.lower()}/")
            if not is_own and (image is None or image.registry != "docker.io"):
                found.setdefault(written_name, f"{name}:{reference.line}")
    return found, unreadable


def logged_date(image: str) -> datetime:
    parts = read_image(image)
    if parts is None:
        raise AgeError("its name must be written in full, without variables")
    if parts.digest is None:
        raise AgeError("it is not pinned by digest")
    if parts.registry != "ghcr.io":
        raise AgeError("nobody but its publisher dates the images of this registry")
    owner = parts.path.partition("/")[0]
    command = ["gh", "attestation", "verify", f"oci://{image}", "--owner", owner]
    dates = [
        datetime.fromisoformat(stamp["timestamp"])
        for attestation in json.loads(run(*command, "--format", "json"))
        for stamp in attestation["verificationResult"]["verifiedTimestamps"]
        if stamp["type"] in INDEPENDENT_CLOCKS
    ]
    if not dates:
        raise AgeError("its attestations hold no independent date")
    return min(dates)


def exceptions(root: Path) -> set[str]:
    path = root / EXCEPTIONS
    if not path.is_file():
        return set()
    entries: Any = json.loads(path.read_text())
    if not isinstance(entries, list):
        raise AgeError("must be a list")
    for entry in entries:
        if not isinstance(entry, dict) or entry.keys() != {"decision", "evidence", "image"}:
            raise AgeError("every exception needs an image, its evidence and a decision")
        if not EVIDENCE.fullmatch(str(entry["evidence"])):
            raise AgeError("the evidence must be an https link")
        if not DECISION.fullmatch(str(entry["decision"])):
            raise AgeError("the decision must be an identifier such as DEC-1")
    return {str(entry["image"]) for entry in entries}


def findings(root: Path, own: str, now: datetime) -> list[str]:
    images, unreadable = external_images(root, own)
    try:
        excepted = exceptions(root)
    except (AgeError, ValueError) as error:
        return [f"{EXCEPTIONS}: {error}"]
    found = [
        *unreadable,
        *(
            f"{EXCEPTIONS}: {image} is not used: remove its exception"
            for image in sorted(excepted - images.keys())
        ),
    ]
    for image, place in images.items():
        if image in excepted and re.search(f"{DIGEST}$", image):
            sys.stderr.write(f"image-ages: {image} passes by a recorded exception\n")
            continue
        try:
            logged = logged_date(image)
        except AgeError as error:
            found.append(f"{place}: the age of {image} cannot be proved: {error}")
            continue
        ready = (logged + MINIMUM_AGE).astimezone(UTC)
        if now < ready:
            found.append(f"{place}: {image} is too new: run again after {ready:%Y-%m-%d %H:%M} UTC")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fail on images from outside Docker Hub that are not 7 days old."
    )
    parser.add_argument("own", help="owner of the repository, whose own images do not wait")
    parser.add_argument("root", nargs="?", type=Path, default=Path())
    arguments = parser.parse_args()
    found = findings(arguments.root, arguments.own, datetime.now(UTC))
    for line in found:
        sys.stdout.write(f"{line}\n")
    sys.stderr.write(f"image-ages: {len(found)} finding(s)\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

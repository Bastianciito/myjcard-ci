#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePath
from typing import Any

from repository_files import listed_files

MINIMUM_AGE = timedelta(days=7)
EXCEPTIONS = ".github/image-exceptions.json"
DIGEST = r"@sha256:[0-9a-f]{64}"
IMAGE = re.compile(
    r"(?<![\w./@:-])(?P<host>(?:[a-z0-9-]+\.)+[a-z]+(?::\d+)?|localhost(?::\d+)?)"
    rf"/(?P<path>[a-z0-9][a-z0-9./_-]*)(?::[\w.-]+)?(?P<digest>{DIGEST})?(?![\w@])"
)
IMAGE_LINE = re.compile(r"\s*(?:FROM\s|COPY\s.*--from=|(?:-\s+)?image:\s)", re.IGNORECASE)
DOCKER_HUB = {"docker.io", "index.docker.io", "registry-1.docker.io", "registry.hub.docker.com"}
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


def external_images(root: Path, own: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in listed_files(root, "--cached", "--others", "--exclude-standard"):
        is_dockerfile = "dockerfile" in PurePath(name).name.lower()
        is_read = is_dockerfile or name.endswith((".sh", ".yaml", ".yml"))
        if not is_read or not (root / name).is_file():
            continue
        for number, line in enumerate((root / name).read_text().splitlines(), start=1):
            for match in IMAGE.finditer(line):
                is_own = f"{match['host']}/{match['path']}".startswith(f"ghcr.io/{own.lower()}/")
                is_image = match["digest"] or IMAGE_LINE.match(line)
                if is_image and not is_own and match["host"] not in DOCKER_HUB:
                    found.setdefault(match[0], f"{name}:{number}")
    return found


def logged_date(image: str) -> datetime:
    match = IMAGE.fullmatch(image)
    if match is None or match["digest"] is None:
        raise AgeError("it is not pinned by digest")
    if match["host"] != "ghcr.io":
        raise AgeError("nobody but its publisher dates the images of this registry")
    owner = match["path"].partition("/")[0]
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
    images = external_images(root, own)
    try:
        excepted = exceptions(root)
    except (AgeError, ValueError) as error:
        return [f"{EXCEPTIONS}: {error}"]
    found = [
        f"{EXCEPTIONS}: {image} is not used: remove its exception"
        for image in sorted(excepted - images.keys())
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

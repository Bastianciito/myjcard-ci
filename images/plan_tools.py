#!/usr/bin/env python3
import json
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from pinned_tools import MANIFEST, ROOT, SCRIPT_IMAGE, SCRIPTS, VERSION, is_newer

MINIMUM_AGE = timedelta(days=7)
GITHUB_FILE = re.compile(
    r"https://github\.com/(?P<repository>[\w.-]+/[\w.-]+)/releases/download/\{tag\}/(?P<file>.+)"
)
HASHICORP_FILE = re.compile(r"https://releases\.hashicorp\.com/(?P<name>[a-z-]+)/.+")
SHA256 = re.compile(r"sha256:([0-9a-f]{64})")
TAG_PAGES = 5
LOOKUP_ERRORS = (subprocess.CalledProcessError, AttributeError, KeyError, TypeError, ValueError)
FAILED_LOOKUP = 3


class Update(NamedTuple):
    tag: str
    published: datetime
    sha256: dict[str, str]


class Choice(NamedTuple):
    update: Update | None
    note: str
    has_failed: bool = False


def run(*command: str) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout.decode()  # noqa: S603


def github_releases(repository: str) -> list[dict[str, Any]]:
    answer = json.loads(run("gh", "api", f"repos/{repository}/releases?per_page=100"))
    return [release for release in answer if not release["draft"] and not release["prerelease"]]


def docker_hub(path: str) -> dict[str, Any]:
    options = ["--proto", "=https", "--fail", "--silent", "--show-error", "--retry", "3"]
    url = f"https://hub.docker.com/v2/repositories/{path}"
    answer = json.loads(run("curl", *options, "--max-time", "60", "--", url))
    if not isinstance(answer, dict):
        raise TypeError(f"{url} does not answer with an object")
    return answer


def newest_first(tags: list[str]) -> list[str]:
    def numbers(tag: str) -> tuple[int, ...]:
        match = VERSION.fullmatch(tag)
        return tuple(map(int, match.groups()[1:])) if match else ()

    return sorted(tags, key=numbers, reverse=True)


def choose(updates: list[Update], now: datetime, skipped: list[str]) -> Choice:
    ordered = {update.tag: update for update in updates}
    notes = [f"{tag} has a file without a date or a hash" for tag in skipped]
    for tag in newest_first(list(ordered)):
        update = ordered[tag]
        ready = update.published + MINIMUM_AGE
        if now >= ready:
            return Choice(update, "; ".join(notes))
        notes.append(f"{tag} waits until {ready:%Y-%m-%d}")
    return Choice(None, "; ".join(notes) or "up to date")


def released_update(release: dict[str, Any], files: dict[str, str]) -> Update | None:
    tag = release["tag_name"]
    assets = {asset["name"]: asset for asset in release["assets"]}
    dates, hashes = [release["published_at"]], {}
    for platform, file in files.items():
        name = file.replace("{tag}", tag).replace("{version}", tag.removeprefix("v"))
        asset = assets.get(name)
        digest = SHA256.fullmatch(str(asset["digest"])) if asset else None
        if asset is None or digest is None:
            return None
        dates += [asset["created_at"], asset["updated_at"]]
        hashes[platform] = digest[1]
    if not all(dates):
        return None
    return Update(tag, max(datetime.fromisoformat(date) for date in dates), hashes)


def tool_choice(tool: dict[str, Any], now: datetime) -> Choice:
    assets = tool["assets"]
    current = next(iter(assets.values()))
    github = {name: GITHUB_FILE.fullmatch(asset["url"]) for name, asset in assets.items()}
    files = {name: match["file"] for name, match in github.items() if match}
    repositories = {match["repository"] for match in github.values() if match}
    if len(files) != len(assets) or len(repositories) != 1:
        return Choice(None, undated_note(current))
    updates, skipped = [], []
    for release in github_releases(repositories.pop()):
        if is_newer(release["tag_name"], current["tag"]):
            update = released_update(release, files)
            if update:
                updates.append(update)
            else:
                skipped.append(release["tag_name"])
    return choose(updates, now, skipped)


def undated_note(asset: dict[str, str]) -> str:
    note = "nobody but its publisher dates its files, so it is updated by hand"
    match = HASHICORP_FILE.fullmatch(asset["url"])
    if match is None:
        return note
    releases = github_releases(f"hashicorp/{match['name']}")
    newer = [r["tag_name"].removeprefix("v") for r in releases]
    newer = [tag for tag in newer if is_newer(tag, asset["tag"])]
    return f"{newest_first(newer)[0]} exists: {note}" if newer else "up to date"


def image_choice(image: re.Match[str], now: datetime) -> Choice:
    name, tag = image["name"], image["tag"]
    path = name if "/" in name else f"library/{name}"
    found = [docker_hub(f"{path}/tags/{tag}")]
    for page in range(1, TAG_PAGES + 1):
        listing = docker_hub(f"{path}/tags?page_size=100&page={page}")
        found += [entry for entry in listing["results"] if is_newer(entry["name"], tag)]
        if not listing.get("next"):
            break
    updates, skipped = [], []
    for entry in found:
        digest = SHA256.fullmatch(str(entry.get("digest")))
        if digest is None or not entry.get("tag_last_pushed"):
            skipped.append(entry["name"])
        elif digest[1] != image["sha256"]:
            pushed = datetime.fromisoformat(entry["tag_last_pushed"])
            updates.append(Update(entry["name"], pushed, {"image": digest[1]}))
    choice = choose(updates, now, skipped)
    if choice.update:
        served = run("crane", "digest", f"{name}:{choice.update.tag}").strip()
        if served != f"sha256:{choice.update.sha256['image']}":
            return Choice(None, f"{choice.update.tag} changed while it was read")
    return choice


def looked_up(name: str, look_up: Callable[[], Choice]) -> Choice:
    try:
        return look_up()
    except LOOKUP_ERRORS as error:
        sys.stderr.write(f"plan-tools: {name}: {error!r}\n")
        return Choice(None, "could not be looked up, see the log", has_failed=True)


def row(name: str, old: str, choice: Choice) -> str:
    new = choice.update.tag if choice.update else ""
    return f"| {name} | {old} | {new} | {choice.note} |"


def main() -> int:
    if len(sys.argv) != 2:
        sys.stderr.write("usage: images/plan_tools.py SUMMARY\n")
        return 2
    now = datetime.now(UTC)
    plan: dict[str, dict[str, Any]] = {"images": {}, "tools": {}}
    rows, has_failed = [], False
    for name, tool in json.loads((ROOT / MANIFEST).read_text()).items():
        choice = looked_up(name, partial(tool_choice, tool, now))
        has_failed |= choice.has_failed
        rows.append(row(name, next(iter(tool["assets"].values()))["tag"], choice))
        if choice.update:
            tag, published, sha256 = choice.update
            plan["tools"][name] = {
                "tag": tag,
                "sha256": sha256,
                "published": published.date().isoformat(),
            }
    texts = "".join((ROOT / script).read_text() for script in SCRIPTS)
    for image in {match[0]: match for match in SCRIPT_IMAGE.finditer(texts)}.values():
        choice = looked_up(image["name"], partial(image_choice, image, now))
        has_failed |= choice.has_failed
        rows.append(row(image["name"], image["tag"], choice))
        if choice.update:
            tag, published, sha256 = choice.update
            plan["images"][image[0]] = {
                "new": f"{image['name']}:{tag}@sha256:{sha256['image']}",
                "published": published.date().isoformat(),
            }
    lines = ["## Pinned tools and images", "", "| Name | Pinned | Proposed | Note |"]
    with Path(sys.argv[1]).open("a") as summary:
        summary.write("\n".join([*lines, "|---|---|---|---|", *rows, ""]))
    if plan["images"] or plan["tools"]:
        sys.stdout.write(f"{json.dumps(plan)}\n")
    return FAILED_LOOKUP if has_failed else 0


if __name__ == "__main__":
    sys.exit(main())

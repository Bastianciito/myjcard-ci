#!/usr/bin/env python3
import json
import re
import sys
from typing import Any

from pinned_tools import MANIFEST, SCRIPT_IMAGE, SCRIPTS, is_newer
from pull_request import DATE, Change, Proposal, RefusedError, file_text, propose

HASH = re.compile(r"[0-9a-f]{64}")
HOW_TO_MERGE = """\
GitHub and Docker Hub set these dates, not the publishers. \
Merge only when every check is green: the checks install the x86-64 Linux files of these tools.

Do not add commits to this branch. The weekly run replaces it, \
or closes this pull request when nothing is left to update."""


def updated_manifest(text: str, updates: dict[str, dict[str, Any]]) -> tuple[str, dict[str, str]]:
    manifest = json.loads(text)
    lines = {}
    for name, update in updates.items():
        assets = manifest.get(name, {}).get("assets", {})
        hashes, tag = update["sha256"], update["tag"]
        if not assets or hashes.keys() != assets.keys():
            raise RefusedError(f"the plan does not hold the files of {name!r}")
        if not all(HASH.fullmatch(value) for value in hashes.values()):
            raise RefusedError(f"a hash of {name} is not a sha256")
        old = next(iter(assets.values()))["tag"]
        if not is_newer(tag, old):
            raise RefusedError(f"{tag!r} is not newer than {old} of {name}")
        for platform, asset in assets.items():
            asset["tag"], asset["sha256"] = tag, hashes[platform]
        lines[name] = change_line(name, old, tag, update["published"])
    return f"{json.dumps(manifest, indent=2)}\n", lines


def updated_script(text: str, updates: dict[str, dict[str, Any]]) -> tuple[str, dict[str, str]]:
    lines = {}
    for old, update in updates.items():
        before, after = SCRIPT_IMAGE.fullmatch(old), SCRIPT_IMAGE.fullmatch(update["new"])
        if before is None or after is None or before["name"] != after["name"]:
            raise RefusedError(f"refusing to replace {old!r} with {update['new']!r}")
        if after["tag"] != before["tag"] and not is_newer(after["tag"], before["tag"]):
            raise RefusedError(
                f"{after['tag']} is not newer than {before['tag']} of {before['name']}"
            )
        if old in text:
            text = text.replace(old, update["new"])
            published = update["published"]
            lines[old] = change_line(before["name"], before["tag"], after["tag"], published)
    return text, lines


def change_line(name: str, old: str, new: str, published: str) -> str:
    if not DATE.fullmatch(published):
        raise RefusedError(f"the publication date of {name} is not a date")
    return f"- `{name}`: `{old}` to `{new}`, published on {published}"


def main() -> int:
    if len(sys.argv) != 3:
        sys.stderr.write("usage: images/propose_tools.py REPOSITORY REVISION\n")
        return 2
    title = "fix(tools): update the pinned tools"
    proposal = Proposal(sys.argv[1], sys.argv[2], "tools-update", title)

    def change_of(plan: dict[str, Any]) -> Change:
        files: dict[str, str] = {}
        lines: dict[str, str] = {}
        for path in (MANIFEST, *SCRIPTS):
            text = file_text(proposal, path)
            if path == MANIFEST:
                new, changed = updated_manifest(text, plan["tools"])
            else:
                new, changed = updated_script(text, plan["images"])
            lines |= changed
            if new != text:
                files[path] = new
        if len(lines) != len(plan["tools"]) + len(plan["images"]) or not files:
            raise RefusedError("the plan does not match the files of the repository")
        return Change(files, "\n\n".join(["\n".join(lines.values()), HOW_TO_MERGE]))

    return propose(proposal, change_of)


if __name__ == "__main__":
    sys.exit(main())

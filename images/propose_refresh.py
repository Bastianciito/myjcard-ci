#!/usr/bin/env python3
import base64
import json
import os
import posixpath
import re
import subprocess
import sys
from typing import Any

BRANCH = "image-refresh"
TITLE = "fix(image): update the base image and system packages"
BASE = re.compile(r"([a-z0-9][a-z0-9./_-]*:[\w.-]+)@sha256:[0-9a-f]{64}")
PACKAGE = re.compile(r"([a-z0-9][a-z0-9+.-]+)=\d[\w.+~:-]*")
VULNERABILITY = re.compile(r"[A-Z]+-[\w-]+")
DATE = re.compile(r"\d{4}-\d\d-\d\d")


class RefusedError(Exception):
    pass


def api(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    command = ["gh", "api", "--method", method, path]
    content = None if body is None else json.dumps(body).encode()
    if content is not None:
        command += ["--input", "-"]
    result = subprocess.run(command, check=True, input=content, stdout=subprocess.PIPE)  # noqa: S603
    return json.loads(result.stdout)


def updated(dockerfile: str, changes: list[dict[str, str]]) -> str:
    for change in changes:
        old, new = change["old"], change["new"]
        names = [
            (before[1], after[1])
            for pattern in (BASE, PACKAGE)
            if (before := pattern.fullmatch(old)) and (after := pattern.fullmatch(new))
        ]
        if len(names) != 1 or names[0][0] != names[0][1]:
            raise RefusedError(f"refusing to replace {old!r} with {new!r}")
        dockerfile, count = re.subn(rf"(?<!\S){re.escape(old)}(?!\S)", new, dockerfile)
        if count == 0:
            raise RefusedError(f"{old} is not in the Dockerfile")
    return dockerfile


def description(plan: dict[str, Any]) -> str:
    created, listed = plan["created"], plan["vulnerabilities"]
    if created and not DATE.fullmatch(created):
        raise RefusedError("the creation date is not a date")
    if not all(VULNERABILITY.fullmatch(identifier) for identifier in listed):
        raise RefusedError("a vulnerability has an unexpected name")
    changes = "\n".join(f"- `{c['old']}` to `{c['new']}`" for c in plan["changes"])
    return f"""The published image has fixable HIGH or CRITICAL vulnerabilities:

{", ".join(listed) or "See the log of the run."}

{changes or "No pin changes. Building the image again installs the fixed packages."}

- The newest base was built on {created or "an unknown date"}.
- Merging it before it is 7 days old uses the exemption for security patches.
- Merge only when the image check is green: it builds and scans exactly this change.
- After the merge, `release-please` proposes the patch release that publishes the image.

Do not add commits to this branch: the next weekly run replaces it.
"""


def push(repository: str, revision: str, path: str, dockerfile: str) -> None:
    parent = api("GET", f"repos/{repository}/git/commits/{revision}")
    entry = {"path": path, "mode": "100644", "type": "blob", "content": dockerfile}
    tree = api(
        "POST",
        f"repos/{repository}/git/trees",
        {"base_tree": parent["tree"]["sha"], "tree": [entry]},
    )
    commit = api(
        "POST",
        f"repos/{repository}/git/commits",
        {"message": TITLE, "tree": tree["sha"], "parents": [revision]},
    )
    reference = f"refs/heads/{BRANCH}"
    matching = api("GET", f"repos/{repository}/git/matching-refs/heads/{BRANCH}")
    if any(match["ref"] == reference for match in matching):
        update = {"sha": commit["sha"], "force": True}
        api("PATCH", f"repos/{repository}/git/{reference}", update)
    else:
        api("POST", f"repos/{repository}/git/refs", {"ref": reference, "sha": commit["sha"]})


def open_pull_request(repository: str, body: str) -> str:
    owner = repository.partition("/")[0]
    query = f"repos/{repository}/pulls?state=open&base=main&head={owner}:{BRANCH}"
    existing = api("GET", query)
    if existing:
        number = existing[0]["number"]
        answer = api("PATCH", f"repos/{repository}/pulls/{number}", {"title": TITLE, "body": body})
    else:
        request = {"title": TITLE, "body": body, "head": BRANCH, "base": "main"}
        answer = api("POST", f"repos/{repository}/pulls", request)
    return str(answer["html_url"])


def main() -> int:
    if len(sys.argv) != 4:
        sys.stderr.write("usage: images/propose_refresh.py REPOSITORY REVISION DOCKERFILE\n")
        return 2
    repository, revision, path = sys.argv[1:]
    path = posixpath.normpath(path)
    plan = json.loads(os.environ["PLAN"])
    try:
        body = description(plan)
        file = api("GET", f"repos/{repository}/contents/{path}?ref={revision}")
        dockerfile = updated(base64.b64decode(file["content"]).decode(), plan["changes"])
    except RefusedError as error:
        sys.stderr.write(f"propose-refresh: {error}\n")
        return 1
    push(repository, revision, path, dockerfile)
    sys.stdout.write(f"proposed {open_pull_request(repository, body)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
import base64
import json
import os
import posixpath
import re
import subprocess
import sys
from typing import Any

from dockerfile import IMAGE, PACKAGE, DockerfileError, replaced

BRANCH = "image-refresh"
TITLE = "fix(image): update the base image and system packages"
BASE_AGE = """\
If it is not known to be 7 days old, record the evidence and the decision for this image \
before merging. The merge does not replace that record."""
HOW_TO_MERGE = """\
Merge only when the image check is green: it builds and scans exactly this change. \
`release-please` then proposes the patch release that publishes the image.

Do not add commits to this branch. The weekly run replaces it, \
or closes this pull request when it is no longer the patch."""
OUTDATED = "The weekly run closed this pull request because it is no longer the patch."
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
            (before["name"], after["name"])
            for pattern in (IMAGE, PACKAGE)
            if (before := pattern.fullmatch(old)) and (after := pattern.fullmatch(new))
        ]
        if len(names) != 1 or names[0][0] != names[0][1]:
            raise RefusedError(f"refusing to replace {old!r} with {new!r}")
        dockerfile = replaced(dockerfile, old, new)
    return dockerfile


def description(plan: dict[str, Any]) -> str:
    created, fixed, remaining = plan["created"], plan["fixed"], plan["remaining"]
    if created and not DATE.fullmatch(created):
        raise RefusedError("the creation date is not a date")
    if not all(VULNERABILITY.fullmatch(identifier) for identifier in [*fixed, *remaining]):
        raise RefusedError("a vulnerability has an unexpected name")
    if not plan["changes"] or not fixed:
        raise RefusedError("the plan fixes nothing")
    changes = "\n".join(f"- `{change['old']}` to `{change['new']}`" for change in plan["changes"])
    text = [f"This change fixes these vulnerabilities of the published image: {', '.join(fixed)}."]
    if remaining:
        text += [f"It does not fix: {', '.join(remaining)}. The run says what to do."]
    text += [changes]
    if any(IMAGE.fullmatch(change["new"]) for change in plan["changes"]):
        text += [
            f"Its publisher says that the new base was built on {created or 'an unknown date'}."
        ]
        text += [BASE_AGE]
    return "\n\n".join([*text, HOW_TO_MERGE])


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


def main_revision(repository: str) -> str:
    return str(api("GET", f"repos/{repository}/git/ref/heads/main")["object"]["sha"])


def open_pull_requests(repository: str) -> list[int]:
    owner = repository.partition("/")[0]
    query = f"repos/{repository}/pulls?state=open&base=main&head={owner}:{BRANCH}"
    return [pull["number"] for pull in api("GET", query)]


def publish_pull_request(repository: str, body: str) -> str:
    existing = open_pull_requests(repository)
    if existing:
        update = {"title": TITLE, "body": body}
        answer = api("PATCH", f"repos/{repository}/pulls/{existing[0]}", update)
    else:
        request = {"title": TITLE, "body": body, "head": BRANCH, "base": "main"}
        answer = api("POST", f"repos/{repository}/pulls", request)
    return str(answer["html_url"])


def close_pull_requests(repository: str) -> None:
    for number in open_pull_requests(repository):
        update = {"body": OUTDATED, "state": "closed"}
        api("PATCH", f"repos/{repository}/pulls/{number}", update)
        sys.stdout.write(f"closed the pull request {number}, which is no longer the patch\n")


def main() -> int:
    if len(sys.argv) != 4:
        sys.stderr.write("usage: images/propose_refresh.py REPOSITORY REVISION DOCKERFILE\n")
        return 2
    repository, revision, path = sys.argv[1:]
    path = posixpath.normpath(path)
    try:
        is_current = main_revision(repository) == revision
        if not os.environ["PLAN"]:
            if is_current:
                close_pull_requests(repository)
            return 0
        if not is_current:
            raise RefusedError("main has moved since this run started: start a new run")
        plan = json.loads(os.environ["PLAN"])
        body = description(plan)
        file = api("GET", f"repos/{repository}/contents/{path}?ref={revision}")
        dockerfile = updated(base64.b64decode(file["content"]).decode(), plan["changes"])
    except (DockerfileError, RefusedError) as error:
        sys.stderr.write(f"propose-refresh: {error}\n")
        return 1
    push(repository, revision, path, dockerfile)
    sys.stdout.write(f"proposed {publish_pull_request(repository, body)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

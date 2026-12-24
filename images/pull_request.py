import base64
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any, NamedTuple

DATE = re.compile(r"\d{4}-\d\d-\d\d")


class RefusedError(Exception):
    pass


class Proposal(NamedTuple):
    repository: str
    revision: str
    branch: str
    title: str


class Change(NamedTuple):
    files: dict[str, str]
    body: str


def api(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    command = ["gh", "api", "--method", method, path]
    content = None if body is None else json.dumps(body).encode()
    if content is not None:
        command += ["--input", "-"]
    result = subprocess.run(command, check=True, input=content, stdout=subprocess.PIPE)  # noqa: S603
    return json.loads(result.stdout)


def file_text(proposal: Proposal, path: str) -> str:
    source = f"repos/{proposal.repository}/contents/{path}?ref={proposal.revision}"
    return base64.b64decode(api("GET", source)["content"]).decode()


def push(proposal: Proposal, files: dict[str, str]) -> None:
    git = f"repos/{proposal.repository}/git"
    parent = api("GET", f"{git}/commits/{proposal.revision}")
    entries = []
    for path, content in files.items():
        mode = "100755" if path.endswith(".sh") else "100644"
        entries.append({"path": path, "mode": mode, "type": "blob", "content": content})
    tree = api("POST", f"{git}/trees", {"base_tree": parent["tree"]["sha"], "tree": entries})
    commit = {"message": proposal.title, "tree": tree["sha"], "parents": [proposal.revision]}
    revision = api("POST", f"{git}/commits", commit)["sha"]
    reference = f"refs/heads/{proposal.branch}"
    matching = api("GET", f"{git}/matching-refs/heads/{proposal.branch}")
    if any(match["ref"] == reference for match in matching):
        api("PATCH", f"{git}/{reference}", {"sha": revision, "force": True})
    else:
        api("POST", f"{git}/refs", {"ref": reference, "sha": revision})


def open_pull_requests(proposal: Proposal) -> list[int]:
    owner = proposal.repository.partition("/")[0]
    query = f"state=open&base=main&head={owner}:{proposal.branch}"
    return [
        pull["number"]
        for pull in api("GET", f"repos/{proposal.repository}/pulls?{query}")
        if pull["head"]["ref"] == proposal.branch
        and pull["head"]["repo"]["full_name"] == proposal.repository
    ]


def publish(proposal: Proposal, body: str) -> str:
    pulls = f"repos/{proposal.repository}/pulls"
    text = {"title": proposal.title, "body": body}
    existing = open_pull_requests(proposal)
    if existing:
        answer = api("PATCH", f"{pulls}/{existing[0]}", text)
    else:
        answer = api("POST", pulls, text | {"head": proposal.branch, "base": "main"})
    return str(answer["html_url"])


def close(proposal: Proposal) -> None:
    for number in open_pull_requests(proposal):
        body = "The weekly run closed this pull request because it is no longer needed."
        update = {"body": body, "state": "closed"}
        api("PATCH", f"repos/{proposal.repository}/pulls/{number}", update)
        sys.stdout.write(f"closed the pull request {number}, which is no longer needed\n")


def propose(proposal: Proposal, change_of: Callable[[dict[str, Any]], Change]) -> int:
    plan = os.environ["PLAN"]
    head = api("GET", f"repos/{proposal.repository}/git/ref/heads/main")["object"]["sha"]
    is_current = head == proposal.revision
    if not plan:
        if is_current:
            close(proposal)
        return 0
    try:
        if not is_current:
            raise RefusedError("main has moved since this run started: start a new run")
        change = change_of(json.loads(plan))
    except RefusedError as error:
        sys.stderr.write(f"propose: {error}\n")
        return 1
    push(proposal, change.files)
    sys.stdout.write(f"proposed {publish(proposal, change.body)}\n")
    return 0

#!/usr/bin/env python3
import base64
import json
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

IMAGE = re.compile(r"(?P<name>[a-z0-9][a-z0-9./_-]*:[\w.-]+)@(?P<digest>sha256:[0-9a-f]{64})")
STAGE = re.compile(
    r"FROM\s+(?:--platform=\S+\s+)?(?P<base>\S+)(?:\s+AS\s+(?P<alias>\S+))?\s*", re.IGNORECASE
)
PACKAGE = re.compile(r"(?<!\S)(?P<name>[a-z0-9][a-z0-9+.-]+)=(?P<version>\d[\w.+~:-]*)(?!\S)")
CANDIDATE = re.compile(r"^(?P<name>\S+):\n(?:  .*\n)*?  Candidate: (?P<version>\S+)$", re.MULTILINE)
PLATFORM = "linux/amd64"
LISTED_VULNERABILITIES = 50


def run(*command: str) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout.decode()  # noqa: S603


def final_image(dockerfile: str) -> tuple[str, str]:
    stages: dict[str, tuple[str, str]] = {}
    alias, base, body = "", "", ""
    for line in dockerfile.splitlines():
        stage = STAGE.fullmatch(line)
        if stage is None:
            body += f"{line}\n"
            if base:
                stages[alias] = (base, body)
            continue
        alias = (stage["alias"] or "").lower()
        base, body = stages.get(stage["base"].lower(), (stage["base"], ""))
        stages[alias] = (base, body)
    return base, body


def newer_packages(image: str, pinned: dict[str, str]) -> list[dict[str, str]]:
    script = 'apt-get update -qq >&2 && apt-cache policy "$@"'
    options = ["--rm", "--platform", PLATFORM, "--user", "0", "--entrypoint", "sh"]
    policy = run("docker", "run", *options, image, "-c", script, "sh", *sorted(pinned))
    found = {match["name"]: match["version"] for match in CANDIDATE.finditer(policy)}
    return [
        {"old": f"{name}={version}", "new": f"{name}={found[name]}"}
        for name, version in sorted(pinned.items())
        if found.get(name, "(none)") not in {version, "(none)"}
    ]


def planned_changes(dockerfile: str) -> tuple[list[dict[str, str]], str]:
    base, body = final_image(dockerfile)
    pinned_base = IMAGE.fullmatch(base)
    if pinned_base is None:
        return [], ""
    newest = f"{pinned_base['name']}@{run('crane', 'digest', pinned_base['name']).strip()}"
    changes = [] if newest == base else [{"old": base, "new": newest}]
    pinned = {match["name"]: match["version"] for match in PACKAGE.finditer(body)}
    if pinned:
        changes += newer_packages(newest, pinned)
    config = json.loads(run("crane", "config", "--platform", PLATFORM, newest))
    return changes, str(config.get("created", ""))[:10]


def fixable(report: dict[str, Any]) -> tuple[list[str], bool]:
    results = [result for result in report.get("Results") or [] if result.get("Vulnerabilities")]
    identifiers = {
        str(vulnerability["VulnerabilityID"])
        for result in results
        for vulnerability in result["Vulnerabilities"]
    }
    has_system_packages = any(result.get("Class") == "os-pkgs" for result in results)
    return sorted(identifiers)[:LISTED_VULNERABILITIES], has_system_packages


def has_release_pull_request(repository: str) -> bool:
    pulls = f"repos/{repository}/pulls?state=open&base=main&per_page=100"
    branches = run("gh", "api", pulls, "--jq", ".[].head.ref").splitlines()
    return any(branch.startswith("release-please--") for branch in branches)


def main() -> int:
    if len(sys.argv) != 5:
        sys.stderr.write("usage: images/plan_refresh.py REPORT REPOSITORY REVISION DOCKERFILE\n")
        return 2
    report, repository, revision, path = sys.argv[1:]
    path = posixpath.normpath(path)
    source = f"repos/{repository}/contents/{path}?ref={revision}"
    dockerfile = base64.b64decode(run("gh", "api", source, "--jq", ".content")).decode()
    changes, created = planned_changes(dockerfile)
    vulnerabilities, has_system_packages = fixable(json.loads(Path(report).read_text()))
    if not changes and has_release_pull_request(repository):
        sys.stderr.write("plan-refresh: merge the open release pull request to publish the fix\n")
    elif changes or has_system_packages:
        plan = {"changes": changes, "created": created, "vulnerabilities": vulnerabilities}
        sys.stdout.write(f"{json.dumps(plan)}\n")
    else:
        sys.stderr.write("plan-refresh: a newer base or system package would not fix the image\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

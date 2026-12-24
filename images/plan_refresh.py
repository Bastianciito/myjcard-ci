#!/usr/bin/env python3
import argparse
import base64
import json
import posixpath
import re
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NamedTuple

from dockerfile import IMAGE, PACKAGE, DockerfileError, Stage, final_stage

NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
VERSION = re.compile(r"\d[\w.+~:-]*")
IDENTIFIER = re.compile(r"[A-Z]+-[\w-]+")
PLATFORM = "linux/amd64"
OLDEST_BUILD = date(2013, 1, 1)
PACKAGE_VERSIONS = Path(__file__).with_name("package-versions.sh")


class PlanError(Exception):
    pass


class Vulnerability(NamedTuple):
    package: str
    identifier: str
    installed: str
    fixed: str


class Versions(NamedTuple):
    candidate: str
    is_newer_than_pin: bool
    is_fixed_in_base: bool
    is_candidate_fixed: bool
    is_pin_fixed: bool


class Refresh(NamedTuple):
    changes: list[dict[str, str]]
    created: str
    outcomes: dict[Vulnerability, str]


FIXED_BY_CHANGE = "fixed by the proposed change"
FIXED_ON_MAIN = "already fixed on `main`"
Found = dict[tuple[str, str], Versions]


def run(*command: str) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout.decode()  # noqa: S603


def system_vulnerabilities(report: dict[str, Any]) -> list[Vulnerability]:
    found = set()
    for result in report.get("Results") or []:
        if result.get("Class") != "os-pkgs":
            continue
        for entry in result.get("Vulnerabilities") or []:
            vulnerability = Vulnerability(
                entry["PkgName"],
                entry["VulnerabilityID"],
                entry["InstalledVersion"],
                entry["FixedVersion"],
            )
            patterns = (NAME, IDENTIFIER, VERSION, VERSION)
            if not all(p.fullmatch(v) for p, v in zip(patterns, vulnerability, strict=True)):
                raise PlanError(f"the report holds an entry that cannot be read: {vulnerability}")
            found.add(vulnerability)
    return sorted(found)


def available_versions(
    image: str, pins: dict[str, str], vulnerabilities: list[Vulnerability]
) -> Found:
    wanted = sorted(
        {(name, "-") for name in pins} | {(item.package, item.fixed) for item in vulnerabilities}
    )
    arguments = [part for name, fixed in wanted for part in (name, pins.get(name, "-"), fixed)]
    options = ["--rm", "--platform", PLATFORM, "--user", "0", "--entrypoint", "sh"]
    script = PACKAGE_VERSIONS.read_text()
    listing = run("docker", "run", *options, image, "-c", script, "sh", *arguments)
    found = {}
    for line in listing.splitlines():
        name, fixed, candidate, *answers = line.split("|")
        found[name, fixed] = Versions(candidate, *(answer == "yes" for answer in answers))
    if sorted(found) != wanted:
        raise PlanError(f"cannot read the packages of {image}")
    return found


def build_date(image: str) -> str:
    config = json.loads(run("crane", "config", "--platform", PLATFORM, image))
    try:
        created = date.fromisoformat(str(config.get("created"))[:10])
    except ValueError:
        return ""
    is_plausible = OLDEST_BUILD <= created <= datetime.now(UTC).date()
    return created.isoformat() if is_plausible else ""


def planned_refresh(stage: Stage, vulnerabilities: list[Vulnerability]) -> Refresh:
    if not vulnerabilities:
        return Refresh([], "", {})
    base = stage.base.text
    pins: dict[str, str] = {}
    for pin in stage.pins:
        name, _, version = pin.text.partition("=")
        if pins.setdefault(name, version) != version:
            raise PlanError(f"{name} is pinned to two versions")
    tag = base.partition("@")[0]
    newest = f"{tag}@{run('crane', 'digest', tag).strip()}"
    if IMAGE.fullmatch(newest) is None:
        raise PlanError(f"cannot read the newest digest of {tag}")
    current = available_versions(base, pins, vulnerabilities)
    latest = available_versions(newest, pins, vulnerabilities) if newest != base else current
    is_base_needed = any(
        item.package not in pins
        and latest[item.package, item.fixed].is_fixed_in_base
        and not current[item.package, item.fixed].is_fixed_in_base
        for item in vulnerabilities
    )
    chosen = latest if is_base_needed else current
    newer = {
        name: chosen[name, "-"].candidate for name in pins if chosen[name, "-"].is_newer_than_pin
    }
    outcomes = {item: outcome(item, pins, newer, current, chosen) for item in vulnerabilities}
    if FIXED_BY_CHANGE not in outcomes.values():
        return Refresh([], "", outcomes)
    changes = [{"old": base, "new": newest}] if is_base_needed else []
    changes += [
        {"old": f"{name}={pins[name]}", "new": f"{name}={version}"}
        for name, version in sorted(newer.items())
    ]
    return Refresh(changes, build_date(newest) if is_base_needed else "", outcomes)


def outcome(
    item: Vulnerability, pins: dict[str, str], newer: dict[str, str], current: Found, chosen: Found
) -> str:
    versions = chosen[item.package, item.fixed]
    pinned = pins.get(item.package)
    if pinned is None:
        is_on_main = current[item.package, item.fixed].is_fixed_in_base
        is_in_change = versions.is_fixed_in_base
        pin = f"{item.package}={versions.candidate}"
        advice = "the distribution offers no fixed version for this base"
        if versions.is_candidate_fixed and PACKAGE.fullmatch(pin):
            advice = f"pin `{pin}` where the final stage installs packages"
    else:
        is_current_fixed = versions.is_candidate_fixed and versions.candidate == pinned
        is_on_main = versions.is_pin_fixed or is_current_fixed
        is_in_change = versions.is_candidate_fixed and item.package in newer
        advice = f"the pin `{item.package}={pinned}` has no fixed version to move to"
    if is_on_main:
        return FIXED_ON_MAIN
    return FIXED_BY_CHANGE if is_in_change else advice


def table_row(item: Vulnerability, text: str) -> str:
    cells = [f"`{item.package}`", item.identifier, f"`{item.installed}`", f"`{item.fixed}`", text]
    return f"| {' | '.join(cells)} |"


def has_release_pull_request(repository: str) -> bool:
    pulls = f"repos/{repository}/pulls?state=open&base=main&per_page=100"
    branches = run("gh", "api", pulls, "--jq", ".[].head.ref").splitlines()
    return any(branch.startswith("release-please--") for branch in branches)


def summary(refresh: Refresh, skipped: list[str], *, is_release_open: bool) -> str:
    lines = ["## Patch of the published image", ""]
    if refresh.outcomes:
        lines += ["| Package | Vulnerability | Installed | Fixed in | What to do |"]
        lines += ["|---|---|---|---|---|"]
        lines += [table_row(item, text) for item, text in refresh.outcomes.items()]
        lines += [""]
    if refresh.changes:
        lines += ["A pull request proposes the change."]
    else:
        lines += ["No change of the base digest or of a pinned version fixes a system package."]
    if FIXED_ON_MAIN in refresh.outcomes.values():
        release = "Merge the open release pull request" if is_release_open else "Publish a release"
        lines += [f"{release} to ship what is {FIXED_ON_MAIN}."]
    if skipped:
        listed = ", ".join(f"`{' '.join(pin.replace('`', '').split())}`" for pin in skipped)
        lines += [f"These pins cannot be read and were not checked: {listed}."]
    lines += ["Application packages and secrets are in the log of the scan, not here."]
    return "\n".join([*lines, ""])


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan the patch of a vulnerable published image.")
    for name in ("report", "repository", "revision", "dockerfile", "summary"):
        parser.add_argument(name)
    arguments = parser.parse_args()
    path = posixpath.normpath(arguments.dockerfile)
    source = f"repos/{arguments.repository}/contents/{path}?ref={arguments.revision}"
    try:
        vulnerabilities = system_vulnerabilities(json.loads(Path(arguments.report).read_text()))
        stage = final_stage(base64.b64decode(run("gh", "api", source, "--jq", ".content")).decode())
        refresh = planned_refresh(stage, vulnerabilities)
    except (DockerfileError, PlanError) as error:
        sys.stderr.write(f"plan-refresh: {error}\n")
        return 1
    is_release_open = has_release_pull_request(arguments.repository)
    with Path(arguments.summary).open("a") as file:
        file.write(summary(refresh, stage.skipped, is_release_open=is_release_open))
    if refresh.changes:
        fixed = {
            f"{item.identifier} in {item.package}"
            for item, text in refresh.outcomes.items()
            if text == FIXED_BY_CHANGE
        }
        remaining = {
            f"{item.identifier} in {item.package}"
            for item, text in refresh.outcomes.items()
            if text not in {FIXED_BY_CHANGE, FIXED_ON_MAIN}
        }
        plan = {
            "changes": refresh.changes,
            "created": refresh.created,
            "fixed": sorted(fixed),
            "remaining": sorted(remaining),
        }
        sys.stdout.write(f"{json.dumps(plan)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

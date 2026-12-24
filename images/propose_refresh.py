#!/usr/bin/env python3
import posixpath
import re
import sys
from typing import Any

from dockerfile import IMAGE, PACKAGE, DockerfileError, replaced
from pull_request import DATE, Change, Proposal, RefusedError, file_text, propose

BASE_AGE = """\
If it is not known to be 7 days old, record the evidence and the decision for this image \
before merging. The merge does not replace that record."""
HOW_TO_MERGE = """\
Merge only when the image check is green: it builds and scans exactly this change. \
`release-please` then proposes the patch release that publishes the image.

Do not add commits to this branch. The weekly run replaces it, \
or closes this pull request when it is no longer the patch."""
VULNERABILITY = re.compile(r"[A-Z]+-[\w-]+ in [a-z0-9][a-z0-9+.-]+")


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
        try:
            dockerfile = replaced(dockerfile, old, new)
        except DockerfileError as error:
            raise RefusedError(str(error)) from error
    return dockerfile


def description(plan: dict[str, Any]) -> str:
    created, fixed, remaining = plan["created"], plan["fixed"], plan["remaining"]
    if created and not DATE.fullmatch(created):
        raise RefusedError("the creation date is not a date")
    if not all(VULNERABILITY.fullmatch(name) for name in [*fixed, *remaining]):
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


def main() -> int:
    if len(sys.argv) != 4:
        sys.stderr.write("usage: images/propose_refresh.py REPOSITORY REVISION DOCKERFILE\n")
        return 2
    repository, revision, path = sys.argv[1:]
    path = posixpath.normpath(path)
    title = "fix(image): update the base image and system packages"
    proposal = Proposal(repository, revision, "image-refresh", title)

    def change_of(plan: dict[str, Any]) -> Change:
        body = description(plan)
        return Change({path: updated(file_text(proposal, path), plan["changes"])}, body)

    return propose(proposal, change_of)


if __name__ == "__main__":
    sys.exit(main())

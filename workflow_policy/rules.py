import re
from collections.abc import Iterator
from typing import Any

import yaml

from workflow_policy.commands import PINNED_IMAGE, runs_a_download, unpinned_images
from workflow_policy.document import load, strings
from workflow_policy.dumps import dumps_context, dumps_in_script

Mapping = dict[Any, Any]

ALLOWED_TRIGGERS = {"pull_request", "push", "schedule", "workflow_call", "workflow_dispatch"}
ALLOWED_SHELLS = {"bash", "python", "sh"}
GITHUB_HOSTED_RUNNER = re.compile(r"ubuntu-\d\d\.\d\d(?:-arm)?")
PINNED_ACTION = re.compile(r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}")
SAME_REPOSITORY = ("./", "$/")
CHECKOUT = re.compile(r"actions/checkout@", re.IGNORECASE)
SECRETS_CONTEXT = re.compile(r"\bsecrets\b(?!\s*\.\s*GITHUB_TOKEN\b)", re.IGNORECASE)
EXPRESSION = re.compile(r"\$\{\{(?:'[^']*(?:'|\Z)|[^'])*?(?:\}\}|\Z)")
STRING_LITERAL = re.compile(r"'[^']*'")
LONGEST_SCRIPT_LINE = 1000
WRITES_ALLOWED_OUTSIDE_MAIN = {"security-events"}


def workflow_findings(text: str, *, is_public: bool) -> list[str]:
    try:
        document = load(text)
    except yaml.YAMLError as error:
        reason = error.args[0] if len(error.args) == 1 else error.__class__.__name__
        return [f"cannot be parsed: {reason}"]
    if "runs" in document and "jobs" not in document:
        runs = document["runs"]
        steps = runs.get("steps") if isinstance(runs, dict) else None
        found = [*_step_findings(steps, "runs"), *_docker_action_findings(runs)]
    else:
        found = [
            *_trigger_findings(document),
            *_default_permission_findings(document),
            *_default_shell_findings(document, "defaults"),
            *_job_findings(document),
        ]
    if is_public:
        found += _public_repository_findings(document)
    found += [
        f"{path}: dumps a whole context"
        for path, value in strings(document)
        if dumps_context(value)
    ]
    return sorted(set(found))


def _triggers(document: Mapping) -> set[str]:
    declared = document.get("on")
    if isinstance(declared, str):
        return {declared}
    return {str(name) for name in declared} if isinstance(declared, dict | list) else set()


def _trigger_findings(document: Mapping) -> Iterator[str]:
    triggers = _triggers(document)
    if not triggers:
        yield "on: no trigger is declared"
    for trigger in triggers - ALLOWED_TRIGGERS:
        yield f"on.{trigger}: is not one of the allowed triggers"


def _runs_outside_main(document: Mapping) -> bool:
    triggers = _triggers(document)
    declared = document.get("on")
    push = declared.get("push") if isinstance(declared, dict) else None
    only_main = isinstance(push, dict) and push.get("branches") == ["main"] and "tags" not in push
    return "pull_request" in triggers or ("push" in triggers and not only_main)


def _default_shell_findings(owner: Mapping, path: str) -> Iterator[str]:
    defaults = owner.get("defaults")
    run = defaults.get("run") if isinstance(defaults, dict) else None
    if isinstance(run, dict) and run.get("shell", "bash") not in ALLOWED_SHELLS:
        yield f"{path}.run.shell: must be bash, sh or python"


def _default_permission_findings(document: Mapping) -> Iterator[str]:
    if document.get("permissions") not in ({}, {"contents": "read"}):
        yield "permissions: the workflow default must be contents: read or {}"


def _job_findings(document: Mapping) -> Iterator[str]:
    jobs = document.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        yield "jobs: no job is declared"
        return
    runs_outside_main = _runs_outside_main(document)
    for name, job in jobs.items():
        path = f"jobs.{name}"
        if not isinstance(job, dict):
            yield f"{path}: is not a mapping"
            continue
        yield from _job_permission_findings(job, path, runs_outside_main=runs_outside_main)
        yield from _default_shell_findings(job, f"{path}.defaults")
        yield from _runner_findings(job, path)
        if "uses" in job:
            yield from _uses_findings(job["uses"], f"{path}.uses")
        yield from _container_findings(job, path)
        yield from _step_findings(job.get("steps"), path)


def _runner_findings(job: Mapping, path: str) -> Iterator[str]:
    runner = job.get("runs-on")
    is_hosted = isinstance(runner, str) and GITHUB_HOSTED_RUNNER.fullmatch(runner)
    if "uses" not in job and not is_hosted:
        yield f"{path}.runs-on: must be a fixed GitHub-hosted ubuntu version"


def _job_permission_findings(job: Mapping, path: str, *, runs_outside_main: bool) -> Iterator[str]:
    permissions = job.get("permissions", {})
    if not isinstance(permissions, dict):
        yield f"{path}.permissions: must list each scope"
        return
    if not runs_outside_main:
        return
    for scope, access in permissions.items():
        if access == "write" and scope not in WRITES_ALLOWED_OUTSIDE_MAIN:
            yield f"{path}.permissions.{scope}: write is allowed only on pushes to main"


def _container_findings(job: Mapping, path: str) -> Iterator[str]:
    services = job.get("services")
    containers = {"container": job.get("container")}
    if isinstance(services, dict):
        containers |= {f"services.{name}": service for name, service in services.items()}
    for name, container in containers.items():
        image = container.get("image") if isinstance(container, dict) else container
        if image is not None and not PINNED_IMAGE.fullmatch(str(image)):
            yield f"{path}.{name}: the image is not pinned by digest"


def _docker_action_findings(runs: object) -> Iterator[str]:
    if not isinstance(runs, dict):
        return
    yield from _argument_findings(runs, "runs")
    image = str(runs.get("image", ""))
    if image.startswith("docker://") and not PINNED_IMAGE.fullmatch(image):
        yield "runs.image: the image is not pinned by digest"


def _argument_findings(owner: Mapping, path: str) -> Iterator[str]:
    for name in ("args", "entrypoint"):
        if any(EXPRESSION.search(value) for _, value in strings(owner.get(name))):
            yield f"{path}.{name}: an expression is interpolated into a command"


def _step_findings(steps: object, path: str) -> Iterator[str]:
    for index, step in enumerate(steps if isinstance(steps, list) else []):
        step_path = f"{path}.steps[{index}]"
        if not isinstance(step, dict):
            yield f"{step_path}: is not a mapping"
            continue
        if "uses" in step:
            yield from _uses_findings(step["uses"], f"{step_path}.uses")
            yield from _action_input_findings(step, step_path)
        if "run" in step:
            yield from _script_findings(str(step["run"]), f"{step_path}.run")
        if step.get("shell", "bash") not in ALLOWED_SHELLS:
            yield f"{step_path}.shell: must be bash, sh or python"


def _uses_findings(reference: object, path: str) -> Iterator[str]:
    text = str(reference)
    if text.startswith(SAME_REPOSITORY):
        return
    pattern = PINNED_IMAGE if text.startswith("docker://") else PINNED_ACTION
    if not pattern.fullmatch(text):
        yield f"{path}: is not pinned by a full commit SHA or digest"


def _action_input_findings(step: Mapping, path: str) -> Iterator[str]:
    inputs = step.get("with")
    named = list(inputs.items()) if isinstance(inputs, dict) else []
    inputs = {str(name).casefold(): value for name, value in named}
    if len(inputs) != len(named):
        yield f"{path}.with: an input is repeated, ignoring case"
    if CHECKOUT.match(str(step["uses"])):
        if inputs.get("persist-credentials") not in (False, "false"):
            yield f"{path}.with: checkout must set persist-credentials: false"
        if "repository" in inputs:
            yield f"{path}.with.repository: checkout is limited to the calling repository"
    yield from _argument_findings(inputs, f"{path}.with")
    if "script" in inputs:
        yield from _script_findings(str(inputs["script"]), f"{path}.with.script")


def _script_findings(script: str, path: str) -> Iterator[str]:
    if "${{" in script:
        yield f"{path}: an expression is interpolated into a script, pass it through env"
    joined = script.replace("\\\n", " ")
    if any(len(line) > LONGEST_SCRIPT_LINE for line in joined.split("\n")):
        yield f"{path}: a line is longer than {LONGEST_SCRIPT_LINE} characters"
        return
    if unpinned_images(joined):
        yield f"{path}: docker runs or pulls an image that is not pinned by digest"
    if runs_a_download(joined):
        yield f"{path}: a download is run without checking its hash"
    for reason in dumps_in_script(joined):
        yield f"{path}: {reason}"


def _public_repository_findings(document: Mapping) -> Iterator[str]:
    jobs = document.get("jobs")
    for name, job in jobs.items() if isinstance(jobs, dict) else []:
        if isinstance(job, dict) and "secrets" in job:
            yield f"jobs.{name}.secrets: public repositories pass no secrets"
    triggers = document.get("on")
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    if isinstance(call, dict) and "secrets" in call:
        yield "on.workflow_call.secrets: public repositories declare no secrets"
    for path, value in strings(document):
        is_condition = path.endswith(".if")
        expressions = [value] if is_condition else EXPRESSION.findall(value)
        code = " ".join(STRING_LITERAL.sub("''", expression) for expression in expressions)
        if SECRETS_CONTEXT.search(code):
            yield f"{path}: uses a secret other than GITHUB_TOKEN"

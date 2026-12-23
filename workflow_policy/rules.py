import re
from collections.abc import Iterator
from typing import Any

import yaml

from workflow_policy.document import load, strings
from workflow_policy.dumps import dumps_context, dumps_in_script

Mapping = dict[Any, Any]

FORBIDDEN_TRIGGERS = {"pull_request_target", "workflow_run"}
PINNED_ACTION = re.compile(r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}")
PINNED_IMAGE = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}")
SAME_REPOSITORY = ("./", "$/")
CHECKOUT = re.compile(r"actions/checkout@", re.IGNORECASE)
SECRETS_CONTEXT = re.compile(r"\bsecrets\b(?!\s*\.\s*GITHUB_TOKEN\b)", re.IGNORECASE)
EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)
STRING_LITERAL = re.compile(r"'(?:''|[^'])*'")
WRITES_ALLOWED_ON_PULL_REQUESTS = {"security-events"}


def workflow_findings(text: str, *, is_public: bool) -> list[str]:
    try:
        document = load(text)
    except yaml.YAMLError as error:
        return [f"cannot be parsed: {error.__class__.__name__}"]
    if "runs" in document and "jobs" not in document:
        runs = document["runs"]
        steps = runs.get("steps") if isinstance(runs, dict) else None
        found = [*_step_findings(steps, "runs"), *_action_image_findings(runs)]
    else:
        found = [
            *_trigger_findings(document),
            *_default_permission_findings(document),
            *_job_findings(document),
        ]
    if is_public:
        found += _secret_findings(document)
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
    for trigger in triggers & FORBIDDEN_TRIGGERS:
        yield f"on.{trigger}: runs privileged on fork code and is forbidden"


def _default_permission_findings(document: Mapping) -> Iterator[str]:
    if document.get("permissions") not in ({}, {"contents": "read"}):
        yield "permissions: the workflow default must be contents: read or {}"


def _job_findings(document: Mapping) -> Iterator[str]:
    jobs = document.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        yield "jobs: no job is declared"
        return
    runs_on_pull_requests = "pull_request" in _triggers(document)
    for name, job in jobs.items():
        path = f"jobs.{name}"
        if not isinstance(job, dict):
            yield f"{path}: is not a mapping"
            continue
        yield from _job_permission_findings(job, path, runs_on_pull_requests=runs_on_pull_requests)
        if "uses" in job:
            yield from _uses_findings(job["uses"], f"{path}.uses")
        yield from _container_findings(job, path)
        yield from _step_findings(job.get("steps"), path)


def _job_permission_findings(
    job: Mapping, path: str, *, runs_on_pull_requests: bool
) -> Iterator[str]:
    permissions = job.get("permissions", {})
    if not isinstance(permissions, dict):
        yield f"{path}.permissions: must list each scope"
        return
    if not runs_on_pull_requests:
        return
    for scope, access in permissions.items():
        if access == "write" and scope not in WRITES_ALLOWED_ON_PULL_REQUESTS:
            yield f"{path}.permissions.{scope}: write is forbidden in a pull_request workflow"


def _container_findings(job: Mapping, path: str) -> Iterator[str]:
    services = job.get("services")
    containers = {"container": job.get("container")}
    if isinstance(services, dict):
        containers |= {f"services.{name}": service for name, service in services.items()}
    for name, container in containers.items():
        image = container.get("image") if isinstance(container, dict) else container
        if image is not None and not PINNED_IMAGE.fullmatch(str(image)):
            yield f"{path}.{name}: the image is not pinned by digest"


def _action_image_findings(runs: object) -> Iterator[str]:
    image = str(runs.get("image", "")) if isinstance(runs, dict) else ""
    if image.startswith("docker://") and not PINNED_IMAGE.fullmatch(image):
        yield "runs.image: the image is not pinned by digest"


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
        if EXPRESSION.search(str(step.get("shell", ""))):
            yield f"{step_path}.shell: an expression is interpolated into a script"


def _uses_findings(reference: object, path: str) -> Iterator[str]:
    text = str(reference)
    if text.startswith(SAME_REPOSITORY):
        return
    pattern = PINNED_IMAGE if text.startswith("docker://") else PINNED_ACTION
    if not pattern.fullmatch(text):
        yield f"{path}: is not pinned by a full commit SHA or digest"


def _action_input_findings(step: Mapping, path: str) -> Iterator[str]:
    inputs = step.get("with")
    inputs = inputs if isinstance(inputs, dict) else {}
    keeps_token = inputs.get("persist-credentials") not in (False, "false")
    if CHECKOUT.match(str(step["uses"])) and keeps_token:
        yield f"{path}.with: checkout must set persist-credentials: false"
    if "script" in inputs:
        yield from _script_findings(str(inputs["script"]), f"{path}.with.script")


def _script_findings(script: str, path: str) -> Iterator[str]:
    if EXPRESSION.search(script):
        yield f"{path}: an expression is interpolated into a script, pass it through env"
    for reason in dumps_in_script(script):
        yield f"{path}: {reason}"


def _secret_findings(document: Mapping) -> Iterator[str]:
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

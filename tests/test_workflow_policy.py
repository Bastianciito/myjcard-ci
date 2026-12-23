import textwrap

import pytest

from workflow_policy.commands import runs_a_download, unpinned_images
from workflow_policy.dumps import dumps_in_script
from workflow_policy.rules import workflow_findings

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
DIGEST = f"sha256:{'0' * 64}"
PUSH_TO_MAIN = "{push: {branches: [main]}}"


def workflow(steps: str = "- run: true", job: str = "", top: str = "", on: str = "push") -> str:
    lines = [
        f"on: {on}",
        "permissions:\n  contents: read" if "permissions:" not in top else "",
        top,
        "jobs:\n  a:\n    runs-on: ubuntu-24.04",
        textwrap.indent(job, "    "),
        "    steps:",
        textwrap.indent(steps, "      "),
    ]
    return "\n".join(line for line in lines if line.strip()) + "\n"


def findings(text: str, *, is_public: bool = True) -> str:
    return "\n".join(workflow_findings(text, is_public=is_public))


def test_wp007_a_compliant_workflow_passes() -> None:
    steps = f"""\
- uses: actions/checkout@{SHA}
  with:
    persist-credentials: false
- uses: $/setup
- uses: ./local
- uses: docker://example/image@{DIGEST}
- env:
    TITLE: ${{{{ github.event.pull_request.title }}}}
    GH_TOKEN: ${{{{ secrets.GITHUB_TOKEN }}}}
  run: echo "$TITLE"
"""
    job = "permissions:\n  contents: read\n  security-events: write"
    assert findings(workflow(steps, job, on="pull_request")) == ""


@pytest.mark.parametrize(
    "reference",
    [
        "actions/checkout@v7",
        "actions/checkout@main",
        "actions/checkout",
        f"actions/checkout@{SHA[:12]}",
        f"actions/checkout@{SHA}0",
        "docker://alpine:3",
        "owner/repository/.github/workflows/a.yml@v1",
    ],
)
def test_wp007_actions_that_are_not_pinned_by_full_sha_fail(reference: str) -> None:
    steps = f"- uses: {reference}\n  with:\n    persist-credentials: false"
    assert "steps[0].uses: is not pinned" in findings(workflow(steps))
    call = f"on: push\npermissions: {{}}\njobs:\n  a:\n    uses: {reference}\n"
    assert "jobs.a.uses: is not pinned" in findings(call)


@pytest.mark.parametrize(
    "trigger",
    [
        "pull_request_target",
        "workflow_run",
        "issue_comment",
        "pull_request_review",
        "pull_request_review_comment",
        "repository_dispatch",
        "future_trigger",
    ],
)
@pytest.mark.parametrize("shape", ["{0}", "[push, {0}]", "{{{0}: {{}}}}"])
def test_wp007_triggers_outside_the_allowed_list_fail(trigger: str, shape: str) -> None:
    assert f"on.{trigger}" in findings(workflow(on=shape.format(trigger)))
    quoted = workflow(on=shape.format(trigger)).replace("on:", '"on":', 1)
    assert f"on.{trigger}" in findings(quoted)


@pytest.mark.parametrize(
    "permissions",
    [
        "permissions: write-all",
        "permissions: read-all",
        "permissions:\n  contents: write",
        "permissions:\n  contents: read\n  packages: write",
    ],
)
def test_wp007_other_default_permissions_fail(permissions: str) -> None:
    assert "permissions: the workflow default" in findings(workflow(top=permissions))


def test_wp007_missing_default_permissions_fail() -> None:
    text = workflow().replace("permissions:\n  contents: read\n", "")
    assert "permissions: the workflow default" in findings(text)


def test_wp007_job_permissions_are_listed_and_only_main_writes() -> None:
    assert "must list each scope" in findings(workflow(job="permissions: write-all"))
    writes = "permissions:\n  id-token: write"
    assert "id-token: write is allowed only" in findings(workflow(job=writes, on="pull_request"))
    assert findings(workflow(job=writes, on=PUSH_TO_MAIN)) == ""
    assert findings(workflow(job=writes, on="workflow_call")) == ""


@pytest.mark.parametrize(
    "push",
    [
        "push",
        "[push]",
        "{push: }",
        "{push: {branches: ['**']}}",
        "{push: {branches: [main, dev]}}",
        "{push: {branches: [main], tags: ['v*']}}",
        "{push: {tags: ['v*']}}",
    ],
)
def test_wp007_pushes_to_any_branch_write_nothing(push: str) -> None:
    writes = "permissions:\n  contents: write"
    assert "contents: write is allowed only" in findings(workflow(job=writes, on=push))
    scans = "permissions:\n  security-events: write"
    assert findings(workflow(job=scans, on=push)) == ""


@pytest.mark.parametrize(
    "runner",
    [
        "self-hosted",
        "[self-hosted, linux]",
        "ubuntu-latest",
        "${{ inputs.runner }}",
        "{group: large}",
        "my-runner",
    ],
)
def test_wp007_jobs_run_only_on_fixed_github_hosted_runners(runner: str) -> None:
    text = workflow().replace("runs-on: ubuntu-24.04", f"runs-on: {runner}")
    assert "jobs.a.runs-on" in findings(text)


@pytest.mark.parametrize("shell", ["${{ inputs.shell }}", "bash -x {0}", "env {0}"])
def test_wp007_default_shells_are_plain(shell: str) -> None:
    defaults = f"defaults:\n  run:\n    shell: {shell}"
    assert "defaults.run.shell" in findings(workflow(top=defaults))
    assert "jobs.a.defaults.run.shell" in findings(workflow(job=defaults))
    assert "steps[0].shell" in findings(workflow(f"- run: true\n  shell: {shell}"))
    assert findings(workflow(top="defaults:\n  run:\n    shell: bash")) == ""


def test_wp007_checkout_never_reads_another_repository() -> None:
    steps = f"""\
- uses: actions/checkout@{SHA}
  with:
    persist-credentials: false
    repository: a/b
    ref: main
- uses: ./x
"""
    assert "with.repository" in findings(workflow(steps))
    assert "with.repository" in findings(workflow(steps.replace("repository:", "Repository:")))


def test_wp007_action_input_names_ignore_case() -> None:
    steps = f"""\
- uses: actions/checkout@{SHA}
  with:
    persist-credentials: false
    Persist-Credentials: true
"""
    assert "an input is repeated" in findings(workflow(steps))
    accepted = steps.replace("    persist-credentials: false\n", "").replace("true", "false")
    assert findings(workflow(accepted)) == ""
    script = f"- uses: a/b@{SHA}\n  with:\n    Script: printenv"
    assert "with.script: prints the environment" in findings(workflow(script))


@pytest.mark.parametrize("name", ["args", "entrypoint"])
def test_wp007_expressions_in_docker_action_commands_fail(name: str) -> None:
    value = "${{ github.event.issue.title }}"
    steps = f"- uses: docker://a/b@{DIGEST}\n  with:\n    {name}: {value}"
    assert f"with.{name}: an expression" in findings(workflow(steps))
    action = f"runs:\n  using: docker\n  image: docker://a/b@{DIGEST}\n  {name}: ['{value}']\n"
    assert f"runs.{name}: an expression" in findings(action)


@pytest.mark.parametrize(
    "script",
    [
        "docker run alpine",
        "docker run --rm -it alpine:latest true",
        'docker run -v "$PWD:/a" --env A=b alpine:3 true',
        "docker run --name=a \\\n  alpine",
        "docker pull alpine:3",
        "docker container run -d alpine",
        "podman run alpine",
        f"docker run a@{DIGEST}; docker create b",
    ],
)
def test_wp007_docker_commands_need_a_digest(script: str) -> None:
    assert unpinned_images(script.replace("\\\n", " "))
    indented = textwrap.indent(script, "    ")
    assert "not pinned by digest" in findings(workflow(f"- run: |\n{indented}"))


@pytest.mark.parametrize(
    "script",
    [
        f"docker run --rm -v a:/b alpine@{DIGEST} true",
        f"docker pull --quiet alpine:3@{DIGEST}",
        'docker pull --quiet "$DATABASE_IMAGE"',
        "docker build .",
        "docker compose run api",
    ],
)
def test_wp007_pinned_docker_commands_pass(script: str) -> None:
    assert not unpinned_images(script)


@pytest.mark.parametrize(
    "script",
    [
        "curl https://x | bash",
        "curl -fsSL https://x | sudo sh -s -- a",
        "wget -qO- https://x | python3",
        "curl https://x | tee a | /bin/sh",
        "bash <(curl https://x)",
        'sh -c "$(curl https://x)"',
        "source <(curl https://x)",
        ". <(curl https://x)",
        'eval "$(wget -qO- https://x)"',
    ],
)
def test_wp007_downloads_are_never_run_directly(script: str) -> None:
    assert runs_a_download(script)
    assert "a download is run" in findings(workflow(f"- run: |\n    {script}"))


@pytest.mark.parametrize(
    "script", ["curl -o a https://x", "curl https://x | jq .", 'a="$(curl https://x)"']
)
def test_wp007_other_downloads_pass(script: str) -> None:
    assert not runs_a_download(script)


@pytest.mark.parametrize(
    "steps",
    [
        '- run: echo "${{ github.event.pull_request.title }}"',
        "- run: |\n    true\n    echo ${{ inputs.name }}",
        f"- uses: actions/github-script@{SHA}\n  with:\n    script: log('${{{{ inputs.a }}}}')",
    ],
)
def test_wp007_expressions_inside_scripts_fail(steps: str) -> None:
    assert "interpolated into a script" in findings(workflow(steps))


@pytest.mark.parametrize(
    ("steps", "job"),
    [
        ("- run: true\n  env:\n    A: ${{ secrets.DEPLOY_KEY }}", ""),
        ("- run: true\n  env:\n    A: ${{ secrets['DEPLOY_KEY'] }}", ""),
        ("- run: true\n  env:\n    A: ${{ SECRETS.deploy_key }}", ""),
        ("- run: true\n  if: secrets.DEPLOY_KEY != ''", ""),
        ("- run: true\n  env:\n    A: ${{ secrets.GITHUB_TOKEN_2 }}", ""),
        ("- run: true\n  env:\n    A: ${{ format('}}', secrets.KEY) }}", ""),
        ("- run: true", "secrets: inherit"),
        ("- run: true", "secrets:\n  a: b"),
    ],
)
def test_wp007_public_repositories_use_no_secret(steps: str, job: str) -> None:
    text = workflow(steps, job)
    assert "secret" in findings(text)
    assert findings(text, is_public=False) == ""


def test_wp007_public_reusable_workflows_declare_no_secrets() -> None:
    call = "\n  workflow_call:\n    secrets:\n      a:\n        required: true"
    assert "on.workflow_call.secrets" in findings(workflow(on=call))


@pytest.mark.parametrize("context", ["env", "github", "secrets", "vars", "github.event"])
def test_wp007_whole_contexts_are_never_dumped(context: str) -> None:
    steps = f"- run: true\n  env:\n    A: ${{{{ toJson( {context} ) }}}}"
    assert "dumps a whole context" in findings(workflow(steps), is_public=False)


@pytest.mark.parametrize(
    "script",
    [
        "env",
        "env | sort",
        "true && env",
        "/usr/bin/env > a",
        "env -0",
        "sudo env",
        "x=$(env)",
        "x=`env`",
        "env -u A",
        "bash -c 'env'",
        "bash -c env",
        'sh -c "env | sort"',
        "compgen -e",
        "cat $GITHUB_EVENT_PATH",
        "python3 -c 'import os; print(os.environ.items())'",
        "python3 -c 'import os; print(os.environ.copy())'",
        'echo "$DEPLOY_TOKEN" | base64',
        'base64 <<<"$API_KEY"',
        "printenv",
        "printenv PATH",
        "export",
        "export -p",
        "set",
        "set | grep A",
        "declare -p",
        "declare -xp",
        "cat /proc/self/environ",
        "python3 -c 'import os; print(os.environ)'",
        "node -p 'process.env'",
        "set -x",
        "set -eux",
        "set -e -x",
        "bash -x a.sh",
        "set -o xtrace",
        "docker compose config",
        "docker compose -f a.yaml \\\n  config",
        "git config --list",
        "git -C a config -l",
        "cat .env",
        "head -n 3 app/.env",
        "cat ~/.docker/config.json",
        "base64 ~/.netrc",
        "npm config list",
        "sops --decrypt a.env",
    ],
)
def test_wp007_scripts_that_print_environment_or_configuration_fail(script: str) -> None:
    assert dumps_in_script(script.replace("\\\n", " "))
    indented = textwrap.indent(script, "    ")
    assert "steps[0].run: " in findings(workflow(f"- run: |\n{indented}"))


@pytest.mark.parametrize(
    "script",
    [
        "env A=b command",
        "env -i sh -c true",
        "env -u A command",
        "python3 -c 'import os; os.environ.get(\"A\")'",
        'crane auth login --password-stdin <<<"$REGISTRY_TOKEN"',
        "set -euo pipefail",
        "set -- a b",
        "export A=b",
        "declare -A map",
        "docker compose config --quiet",
        "docker compose -f a.yaml config -q",
        "cp .env.example .env",
        "echo environment",
        "git config user.name a",
        "python3 -c 'import os; os.environ[\"A\"]'",
        "bash -euo pipefail a.sh",
        "just check",
        "trivy config .",
    ],
)
def test_wp007_ordinary_scripts_pass(script: str) -> None:
    assert dumps_in_script(script) == []


def test_wp007_checkout_never_keeps_its_token() -> None:
    assert "persist-credentials" in findings(workflow(f"- uses: actions/checkout@{SHA}"))


def test_wp007_job_containers_are_pinned_by_digest() -> None:
    assert "jobs.a.container" in findings(workflow(job="container: alpine:3"))
    assert "services.db" in findings(workflow(job="services:\n  db:\n    image: postgres:18"))
    assert findings(workflow(job=f"container: alpine@{DIGEST}")) == ""


def test_wp007_composite_actions_follow_the_same_rules() -> None:
    steps = "    - uses: a/b@v1\n    - run: env\n      shell: bash\n"
    text = f"runs:\n  using: composite\n  steps:\n{steps}"
    found = findings(text)
    assert "runs.steps[0].uses" in found
    assert "runs.steps[1].run: prints the environment" in found
    docker = "runs:\n  using: docker\n  image: docker://alpine:3\n"
    assert "runs.image" in findings(docker)


@pytest.mark.parametrize("text", ["", "- a\n", "a: [\n", workflow() + "permissions: write-all\n"])
def test_wp007_files_that_cannot_be_read_fail(text: str) -> None:
    assert "cannot be parsed" in findings(text)

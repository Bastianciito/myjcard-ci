# myjcard-ci

Reusable GitHub Actions workflows and the `no-comments` checker shared by the myjcard repositories. It holds no secrets.

## Workflows

Call a workflow from a job, pinned by the full commit SHA of this repository. Grant the job exactly the permissions of the table: a called workflow can only lower them.

| Workflow | What it does | Inputs | Permissions of the calling job |
|----------|--------------|--------|--------------------------------|
| `api-gate.yml` | Repository gate, `just check`, `pip-audit`, OSV-Scanner, CodeQL | `database-image` (by digest) | `contents: read`, `security-events: write` |
| `web-gate.yml` | Repository gate, `just check`, `pnpm audit --prod`, OSV-Scanner, CodeQL | none | `contents: read`, `security-events: write` |
| `db-gate.yml` | Repository gate, `just check`, Trivy configuration scan | none | `contents: read` |
| `infra-gate.yml` | Repository gate, `just check`, Trivy configuration scan, optional `just tf-check` | `terraform` | `contents: read` |
| `repository-gate.yml` | Comments, private files, workflow policy, `actionlint`, gitleaks over the whole history | `javascript-by-eslint` | `contents: read` |
| `image-build.yml` | Builds for amd64 and tests; a second job scans with Trivy and writes an SBOM; publishes nothing | `context`, `image-check` | `contents: read` |
| `published-image-scan.yml` | Scans the published image of the newest release | none | `contents: read`, `packages: read` |
| `service-release.yml` | `release-please`; publishes the image of a release that has none and only builds and scans it otherwise; outside a push it also scans the published image | `context`, `image-check` | `contents`, `issues`, `pull-requests`, `id-token` and `packages`: `write` |

`service-release.yml` uses `release-please.yml` and `image-publish.yml`, which can also be called alone.

### Gates of a pull request

```yaml
name: CI

on:
  pull_request:

permissions:
  contents: read

jobs:
  gate:
    permissions:
      contents: read
      security-events: write
    uses: Bastianciito/myjcard-ci/.github/workflows/web-gate.yml@<commit sha>

  image:
    uses: Bastianciito/myjcard-ci/.github/workflows/image-build.yml@<commit sha>
    with:
      image-check: scripts/image-smoke.sh
```

`image-check` is a script of the calling repository. It gets the name of the local image as its only argument.

### Release from `main`

```yaml
name: Release

on:
  push:
    branches: [main]
  schedule:
    - cron: "17 5 * * 1"
  workflow_dispatch:

permissions:
  contents: read

jobs:
  release:
    permissions:
      contents: write
      id-token: write
      issues: write
      packages: write
      pull-requests: write
    uses: Bastianciito/myjcard-ci/.github/workflows/service-release.yml@<commit sha>
    with:
      image-check: scripts/image-smoke.sh
```

The calling repository holds `release-please-config.json` and `.release-please-manifest.json`, and its package lives at the repository root (path `.`).

An image is published in this order: build, test, Trivy, SBOM, push by digest, signature, SBOM attestation, verification of both and, last, the version tag. A failed step leaves no version tag behind, and a version tag is never overwritten. The publish job accepts only the exact files and the SBOM of the scan. The published commit must be on `main` and be the commit of the run.

The scan runs in its own job, which never holds the code of the calling repository. The scripts of that repository run only in the build job, so they cannot change the scan, its settings or its result.

### The weekly run

It does two independent things:

- **It scans the published image**, the one of the newest release, by digest. The run turns red when that image has a fixable HIGH or CRITICAL vulnerability, even when a rebuild would already be clean. It publishes nothing: the fix ships with the next release.
- **It rebuilds and scans the image of `main`.** Base images are pinned by digest, so the rebuild gets new system packages but not a new base.

Before the first release there is no published image, so the scan passes and says so. A release without a readable image turns the run red, because its publication failed.

### When a release fails

`release-please` creates the GitHub release before the image is built, so a failed run can leave a release without an image. The version is still free:

- **The cause was temporary**: select "Re-run all jobs" in the failed run. It finds the release of its commit without an image and publishes it. "Re-run failed jobs" also works for one day, while the built image is kept.
- **The code or a dependency must change**, for example after a red scan: merge the fix and the next release. The failed version stays without an image.

Only the run of the release commit can publish it; a later run builds another commit.

### Verifying an image

This repository is public, so anyone can call `image-publish.yml` and get a signature with its identity. **Always check the calling repository and branch too**, never the identity alone:

```sh
cosign verify \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github\.com/Bastianciito/myjcard-ci/\.github/workflows/image-publish\.yml@[0-9a-f]{40}$' \
  --certificate-github-workflow-repository Bastianciito/<repository> \
  --certificate-github-workflow-ref refs/heads/main \
  ghcr.io/bastianciito/<repository>@sha256:<digest>
```

## Scan settings and exceptions

Trivy, syft, gitleaks, OSV-Scanner and `actionlint` read only the files of [`policy/`](policy). A `.trivyignore`, `.syft.yaml`, `.gitleaks.toml`, `.gitleaksignore` or `osv-scanner.toml` in a calling repository has no effect on these workflows. An exception is a reviewed change here, and the calling repositories get it when they move to the new commit.

`pnpm audit` is the exception: it still reads the `auditConfig` of the calling repository. OSV-Scanner checks the same lockfile without it.

## Local gates

The comments and private files gates also run as `pre-commit` hooks. They need Python 3.12 or later and nothing else.

```yaml
- repo: https://github.com/Bastianciito/myjcard-ci
  rev: <commit sha>
  hooks:
    - id: no-comments
    - id: no-private-files
```

### `no-comments`

It fails on any comment, docstring or commented-out code in Python, shell, SQL, Terraform, YAML, Dockerfile, Caddyfile, `justfile`, TOML, JSON, CSS, Alloy, environment and ignore files. It also fails on a file type it has no rule for and on a quote it cannot follow.

- Allowed: a shebang on the first line, `# noqa: <rule>` and `# type: ignore[<code>]`.
- JavaScript and TypeScript are refused unless the repository checks them with its own ESLint rule and passes `--javascript-by-eslint` (`args: [--javascript-by-eslint]` in the hook).
- `uv.lock`, `pnpm-lock.yaml` and `.terraform.lock.hcl` are generated and exempt. A repository cannot exempt its own files.
- Heredocs and YAML block texts are data: only their whole-line `#` comments fail. `run` and `script` blocks are read as shell.

### Workflow policy

`check_workflows.py` fails when a workflow or action:

- uses an action that is not pinned by a full commit SHA, or an image that is not pinned by digest;
- has default permissions other than `contents: read`, or gives write permissions to a workflow that runs on pull requests or on pushes outside `main` (`security-events` excepted);
- has a trigger other than `pull_request`, `push`, `schedule`, `workflow_call` and `workflow_dispatch`;
- runs on anything but a fixed GitHub-hosted Ubuntu version, or with a shell other than `bash`, `sh` or `python`;
- interpolates an expression into a script or into the command of a Docker action;
- checks out another repository, or keeps the checkout token;
- runs or pulls a Docker image that is not pinned by digest, or runs a download without checking it;
- uses a secret other than `GITHUB_TOKEN` in a public repository.

It also looks for scripts that print the environment, configuration or secrets. That part is a safety net against mistakes: no list of commands is complete, and it reads the workflow files, not the scripts they call. Review is what stops a deliberate leak.

## GitHub settings

A workflow cannot change these. The owner sets them once per public repository:

1. **Settings > Actions > General > Approval for running fork pull request workflows**: "Require approval for all external contributors".
2. **Settings > Actions > General > Actions permissions**: "Require actions to be pinned to a full-length commit SHA".
3. **Settings > Actions > General > Workflow permissions**: "Read repository contents and packages permissions", and "Allow GitHub Actions to create and approve pull requests" for `release-please` in the repositories that release an image.
4. **Settings > Advanced Security**: secret scanning with push protection and Dependabot alerts on; CodeQL default setup off, because these workflows run CodeQL.
5. **Settings > Rules > Rulesets**: protect `main`, require a pull request and require the checks of the gate and the image. **Without required checks no gate is binding**: a pull request can edit its own workflow and drop them.
6. **Package settings > Change visibility > Public**, after the first image of each repository is published. Also check there that the package is linked to its repository.

GitHub holds the checks of a pull request opened by `release-please` until someone with write access selects "Approve workflows to run".

## Development

Requirements: `git`, `curl`, Python 3.12 or later, [`uv`](https://docs.astral.sh/uv/), [`just`](https://just.systems) and [`pre-commit`](https://pre-commit.com). `just image-check` also needs Docker and `jq`.

```sh
just hooks
just check
just tools
just image-check
```

- `just hooks` installs the `pre-commit` and `commit-msg` git hooks.
- `just check` runs every local gate.
- `just tools` installs the pinned tools of `tools.json` in `.tools`, after checking their hash.
- `just image-check` builds, scans and publishes test images to a throwaway local registry.

## Contributing

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org). Secrets never enter the repository: `gitleaks` scans every commit.

## License

Licensed under the [MIT License](LICENSE).

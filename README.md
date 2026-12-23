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
| `image-build.yml` | Builds for amd64, tests, scans with Trivy and writes an SBOM; publishes nothing | `context`, `image-check` | `contents: read` |
| `service-release.yml` | `release-please`; publishes the image when it creates a release and only builds and scans it otherwise | `context`, `image-check` | `contents`, `issues`, `pull-requests`, `id-token` and `packages`: `write` |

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

The calling repository holds `release-please-config.json` and `.release-please-manifest.json`. The weekly run rebuilds the image from its base, so a new vulnerability with a fix turns the run red even when the code does not change.

An image is published in this order: build, test, Trivy, SBOM, push by digest, signature, SBOM attestation, verification of both and, last, the version tag. A failed step leaves no version behind, and a version is never overwritten.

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
- has default permissions other than `contents: read`, or writes from a `pull_request` workflow (`security-events` excepted);
- runs on `pull_request_target` or `workflow_run`;
- interpolates an expression into a script, prints the environment or configuration, or keeps the checkout token;
- uses a secret other than `GITHUB_TOKEN` in a public repository.

## GitHub settings

A workflow cannot change these. The owner sets them once per public repository:

1. **Settings > Actions > General > Approval for running fork pull request workflows**: "Require approval for all external contributors".
2. **Settings > Actions > General > Actions permissions**: "Require actions to be pinned to a full-length commit SHA".
3. **Settings > Actions > General > Workflow permissions**: "Read repository contents and packages permissions", and "Allow GitHub Actions to create and approve pull requests" for `release-please` in the repositories that release an image.
4. **Settings > Advanced Security**: secret scanning with push protection and Dependabot alerts on; CodeQL default setup off, because these workflows run CodeQL.
5. **Package settings > Change visibility > Public**, after the first image of each repository is published. Also check there that the package is linked to its repository.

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

# myjcard-ci

Reusable GitHub Actions workflows and the `no-comments` checker shared by the myjcard repositories. It holds no secrets.

## Workflows

Call a workflow from a job, pinned by the full commit SHA of a release of this repository, with its version next to it. Grant the job exactly the permissions of the table: a called workflow can only lower them.

| Workflow | What it does | Inputs | Permissions of the calling job |
|----------|--------------|--------|--------------------------------|
| `api-gate.yml` | Repository gate, `just check`, `pip-audit`, OSV-Scanner, CodeQL | `database-image` (by digest) or `database-revision` | `contents: read`, `security-events: write` |
| `web-gate.yml` | Repository gate, `just check`, `pnpm audit --prod`, OSV-Scanner, CodeQL | none | `contents: read`, `security-events: write` |
| `db-gate.yml` | Repository gate, `just check`, Trivy configuration scan | none | `contents: read` |
| `infra-gate.yml` | Repository gate, `just check`, Trivy configuration scan, optional `just tf-check` | `terraform` | `contents: read` |
| `repository-gate.yml` | Comments, private files, workflow and update policy, age of images, `actionlint`, gitleaks over the whole history | `javascript-by-eslint` | `contents: read` |
| `image-build.yml` | Builds for amd64 and tests; a second job scans with Trivy and writes an SBOM; publishes nothing | `context`, `image-check` | `contents: read` |
| `published-image-scan.yml` | Scans the published image of the newest release and proposes its patch | `context` | `contents: write`, `packages: read`, `pull-requests: write` |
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
    uses: Bastianciito/myjcard-ci/.github/workflows/web-gate.yml@<commit sha> # v0.1.0

  image:
    uses: Bastianciito/myjcard-ci/.github/workflows/image-build.yml@<commit sha> # v0.1.0
    with:
      image-check: scripts/image-smoke.sh
```

`image-check` is a script of the calling repository. It gets the name of the local image as its only argument.

### The database of the API gate

`api-gate.yml` needs exactly one of these inputs:

- **`database-image`**: the published image, pinned by digest. This is the normal form.
- **`database-revision`**: a full commit SHA on `main` of `myjcard-db`. The gate builds the image from it, so the same integration tests run before the first image is published. Any other commit is refused.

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
    uses: Bastianciito/myjcard-ci/.github/workflows/service-release.yml@<commit sha> # v0.1.0
    with:
      image-check: scripts/image-smoke.sh
```

The calling repository holds `release-please-config.json` and `.release-please-manifest.json`, and its package lives at the repository root (path `.`).

An image is published in this order: build, test, Trivy, SBOM, push by digest, signature, SBOM attestation, verification of both and, last, the version tag. A failed step leaves no version tag behind, and a version tag is never overwritten. The publish job accepts only the exact files and the SBOM of the scan. The published commit must be on `main` and be the commit of the run.

The scan runs in its own job, which never holds the code of the calling repository. The scripts of that repository run only in the build job, so they cannot change the scan, its settings or its result.

### The weekly run

It does two independent things:

- **It scans the published image**, the one of the newest release, by digest. The run turns red when that image has a fixable HIGH or CRITICAL vulnerability, even when a rebuild would already be clean. It then proposes the patch, as described below.
- **It rebuilds and scans the image of `main`.** Base images are pinned by digest, so the rebuild gets new system packages but not a new base.

Before the first release there is no published image, so the scan passes and says so. A release without a readable image turns the run red, because its publication failed.

### The patch of a vulnerable image

The weekly run looks at each fixable HIGH or CRITICAL vulnerability of a system package and checks, in the base image itself, which change would fix it:

- the newest digest of the same tag, for the base image of the final stage;
- the newest version of the distribution, for the packages that stage installs as `name=version`.

**Only when such a change fixes at least one of them** does it open one pull request, `fix(image): update the base image and system packages`, or replace the one that is open. The new base is part of it only when the base is what fixes something.

Otherwise it opens nothing, and closes the pull request of an earlier run, because it is no longer the patch. The summary of the run lists every vulnerable system package with its installed and fixed versions and what to do, for example which version to pin. The run stays red until a release fixes the image.

**It never merges.** The steps are:

1. Read the vulnerabilities and the changes in the pull request.
2. If the new base is not known to be 7 days old, first record the evidence and the decision for that image. Merging does not replace that record.
3. Select "Approve workflows to run" and wait for the image check, which builds and scans the change.
4. Merge it. `release-please` then opens or updates its release pull request.
5. Merge the release pull request. That publishes the patched image.

To run it again after `main` has changed, start a new run: re-running an old one proposes nothing. It cannot fix a vulnerable application dependency or a file copied from another stage; those need an update of their own. It understands a Dockerfile whose final base is `name:tag@digest` and is based on Debian; anything else is an error.

### When a release fails

`release-please` creates the GitHub release before the image is built, so a failed run can leave a release without an image. The version is still free:

- **The cause was temporary**: select "Re-run all jobs" in the failed run. It finds the release of its commit without an image and publishes it. "Re-run failed jobs" also works for one day, while the built image is kept. If the first release of a repository failed, use "Re-run failed jobs": the registry may refuse to say whether an image exists before the first one does.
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
  rev: <commit sha> # frozen: v0.1.0
  hooks:
    - id: no-comments
    - id: no-private-files
```

### `no-comments`

It fails on any comment, docstring or commented-out code in Python, shell, SQL, Terraform, YAML, Dockerfile, Caddyfile, `justfile`, TOML, JSON, CSS, Alloy, environment and ignore files. It also fails on a file type it has no rule for and on a quote it cannot follow.

- Allowed: a shebang on the first line, `# noqa: <rule>` and `# type: ignore[<code>]`.
- Also allowed, with nothing else on the line: `# vX.Y.Z` after `uses: <action>@<commit SHA>` in a workflow or action, and `# frozen: X.Y.Z`, with a `v` if the tag has one, after `rev: <commit SHA>` in `.pre-commit-config.yaml`.
- JavaScript and TypeScript are refused unless the repository checks them with its own ESLint rule and passes `--javascript-by-eslint` (`args: [--javascript-by-eslint]` in the hook).
- `uv.lock`, `pnpm-lock.yaml` and `.terraform.lock.hcl` are generated and exempt. A repository cannot exempt its own files.
- Heredocs and YAML block texts are data: only their whole-line `#` comments fail. `run` and `script` blocks are read as shell.

### Versions of the pins

`check_pins.py` asks GitHub whether each of those versions, exactly as written, is the tag of the commit it stands next to. It runs in `repository-gate.yml` and, in this repository, with `just pins`. It needs the network, so `just check` does not run it. Without the network it fails and says so; it never passes unchecked.

### Workflow policy

`check_workflows.py` fails when a workflow or action:

- cannot be parsed, repeats a key or uses a YAML alias;
- uses an action that is not pinned by a full commit SHA, or an image that is not pinned by digest;
- has default permissions other than `contents: read`, or gives write permissions to a workflow that runs on pull requests or on pushes outside `main` (`security-events` excepted);
- has a trigger other than `pull_request`, `push`, `schedule`, `workflow_call` and `workflow_dispatch`;
- runs on anything but a fixed GitHub-hosted Ubuntu version, or with a shell other than `bash`, `sh` or `python`;
- interpolates an expression into a script or into the command of a Docker action;
- checks out another repository, or keeps the checkout token;
- runs or pulls a Docker image that is not pinned by digest, or runs a download without checking it;
- uses a secret other than `GITHUB_TOKEN` in a public repository.

It also looks for scripts that print the environment, configuration or secrets. That part is a safety net against mistakes: no list of commands is complete, and it reads the workflow files, not the scripts they call. Review is what stops a deliberate leak.

## Updates

Dependabot, which is part of GitHub, proposes the updates of every repository. Nothing merges on its own, and no third-party app has access.

### `.github/dependabot.yml`

Each repository holds its own file, because Dependabot has no shared one. `check_dependabot.py` checks it in `repository-gate.yml`, and a repository without the file fails. An entry looks like this:

```yaml
version: 2
updates:
  - package-ecosystem: docker
    directory: /image
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
    commit-message:
      prefix: fix
      include: scope
    ignore:
      - dependency-name: postgres
        update-types: ["version-update:semver-major"]
```

- **Every entry waits 7 days** and excludes no dependency from it. Dependabot does not apply this wait to security updates, which need their own [setting](#github-settings).
- **`interval` is `weekly` or `daily`**, and `directory` or `directories` name existing directories.
- **Everything in use has an entry for its directory**: Dockerfiles that use an image, `uv.lock`, `pnpm-lock.yaml`, `.terraform.lock.hcl`, `.pre-commit-config.yaml` and the workflows. Compose files are not on this list, so review those by hand.
- **Allowed ecosystems**: `docker`, `docker-compose`, `github-actions`, `npm`, `pip`, `pre-commit`, `terraform` and `uv`.
- **`ignore` may only hold major versions.** That form does not hide security updates. It is required for `postgres` where that image is used, because a major version needs a data migration. Dependabot names an image by its path without the registry, so `docker.io/library/postgres` needs `library/postgres`.
- **Images, Python and npm use `fix` or `deps`**, so they cause a release.
- The file is `.github/dependabot.yml`. A `.github/dependabot.yaml` fails.
- Options that skip updates or give access to credentials are refused, for example `allow`, `registries` and `target-branch`.

The 7 days of `exclude-newer` in `pyproject.toml` also apply to a security update. If Dependabot cannot open one for that reason, update the package by hand and add it to `exclude-newer-package` in the same pull request.

### Images from outside Docker Hub

Dependabot knows the date of an image only on Docker Hub, so it proposes images of other registries at once. `check_image_ages.py` runs in `repository-gate.yml` and fails until such an image is 7 days old. The images of the repository owner do not wait.

What it reads:

- **Dockerfiles and Containerfiles**: `FROM`, `COPY --from` and `RUN --mount=…,from=`.
- **YAML files**: `image:`, `container:` in workflows, `docker://` and `dockerfile_inline`.
- **Any text of those files and of `.sh` and `.bash` scripts**: names with a digest, `docker://`, and names with both a registry and a tag.

A name in one of those places that holds a variable fails, because nobody can tell which image it is. The exception is a required variable of Compose, such as `${IMAGE:?set IMAGE}`: its value comes from outside the file, and nothing checks it here.

**Not read, so review them by hand**: `.env` files, Terraform, justfiles, Python, JavaScript and scripts without an extension, and in a script a name built from variables or without tag and digest.

- **The date** is the moment the image was signed, as recorded by the public log of Sigstore and verified with `gh attestation verify`. The log sets it, so the publisher cannot write an older one. The publisher could still sign an image and make it public later.
- **An image without such a date fails.** That covers every registry except `ghcr.io`.
- **When it is too new**, the check says from when it passes. Select "Re-run failed jobs" after that moment.

A security patch that cannot wait needs a recorded exception. Add it to `.github/image-exceptions.json` in the pull request that updates the image:

```json
[
  {
    "image": "ghcr.io/<owner>/<image>:<version>@sha256:<digest>",
    "evidence": "https://<advisory that this version fixes>",
    "decision": "<identifier of the recorded decision, such as DEC-1>"
  }
]
```

It lets only that digest through. The check also fails while the file names an image that is no longer used, so remove the exception with the next update.

### Tools of this repository

Dependabot does not read `tools.json` or the images pinned in scripts. `tools-update.yml` looks for newer versions every week and keeps one pull request, `fix(tools): update the pinned tools`. It plans without write access, and a second job accepts only a newer version of the same tool or image.

- **Each file waits 7 days from its own date**, because the files of a release can be replaced. GitHub sets the dates of release files, and Docker Hub sets those of images.
- **A failed lookup does not stop the others.** The summary names it, and the run ends red.
- **Terraform is never proposed**, because only its publisher dates its files. The summary of the run says when a newer version exists. To update it, wait 7 days, download its files, compare them with the signed `SHA256SUMS`, and change `tools.json` by hand.

## Versions

`release-please` keeps a release pull request open. Merging it creates the tag, the GitHub release and `CHANGELOG.md`. The first version is `v0.1.0`. While the version is `0.x`, a breaking change raises the minor number.

Callers pin the commit of a release, never the tag. A fix reaches them when they move to its commit.

## GitHub settings

A workflow cannot change these. The owner sets them once per public repository. **Private repositories need Dependabot alerts and Dependabot security updates of item 4 too**, because without them nobody learns of a vulnerable dependency there:

1. **Settings > Actions > General > Approval for running fork pull request workflows**: "Require approval for all external contributors".
2. **Settings > Actions > General > Actions permissions**: "Require actions to be pinned to a full-length commit SHA".
3. **Settings > Actions > General > Workflow permissions**: "Read repository contents and packages permissions", and "Allow GitHub Actions to create and approve pull requests" for `release-please` in this repository and in those that release an image.
4. **Settings > Advanced Security**: secret scanning with push protection, Dependabot alerts and Dependabot security updates on; CodeQL default setup off, because these workflows run CodeQL. **Security updates are a separate setting from alerts**: without it Dependabot opens no pull request for a vulnerability, and the normal update waits 7 days.
5. **Settings > Rules > Rulesets**: protect `main`, require a pull request and require the checks of the gate and the image. In this repository, also require "Pinned tools", the only job that installs some of the tools. **Without required checks no gate is binding**: a pull request can edit its own workflow and drop them.
6. **Package settings > Change visibility > Public**, after the first image of each repository is published. Also check there that the package is linked to its repository.
7. **Settings > Rules > Rulesets**, in this repository: a tag ruleset for `v*` that blocks updates and deletions, so a version always names the same commit.

GitHub holds the checks of a pull request opened by `release-please` or a weekly run until someone with write access selects "Approve workflows to run".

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
- `just pins` checks the version next to each pin against GitHub.
- `just image-check` builds, scans and publishes test images to a throwaway local registry.

## Contributing

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org). Secrets never enter the repository: `gitleaks` scans every commit.

## License

Licensed under the [MIT License](LICENSE).

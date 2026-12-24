set shell := ["bash", "-euo", "pipefail", "-c"]

export PATH := justfile_directory() / ".tools" + ":" + env("PATH")

uv_run := "uv run --frozen --group dev"

default:
    @just --list

hooks: (_require "pre-commit")
    pre-commit install --install-hooks --hook-type pre-commit --hook-type commit-msg

tools: (_require "python3" "curl")
    python3 install_tools.py .tools actionlint crane gitleaks syft trivy

check: lint typecheck gates test precommit

pins: (_require "uv" "git")
    {{ uv_run }} python check_pins.py

lint: (_require "uv")
    uv lock --check
    {{ uv_run }} ruff check .
    {{ uv_run }} ruff format --check .

typecheck: (_require "uv")
    {{ uv_run }} mypy

gates: (_require "uv" "git" "python3" "curl")
    {{ uv_run }} python check_comments.py
    {{ uv_run }} python check_private_files.py
    {{ uv_run }} python check_workflows.py --public
    {{ uv_run }} python check_dependabot.py
    [ -x .tools/actionlint ] || python3 install_tools.py .tools actionlint
    .tools/actionlint -config-file policy/actionlint.yaml -shellcheck= -pyflakes=
    [ -x .tools/gitleaks ] || python3 install_tools.py .tools gitleaks
    ./scan_history.sh .
    tests/scan-history.sh

test: (_require "uv" "git")
    {{ uv_run }} pytest

precommit: (_require "pre-commit")
    pre-commit run --all-files

image-check: (_require "docker" "crane" "curl" "jq" "syft" "trivy")
    tests/image-pipeline.sh

_require +tools:
    @for tool in {{ tools }}; do command -v "$tool" >/dev/null || { echo "missing required tool: $tool" >&2; exit 1; }; done

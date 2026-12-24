import re
from pathlib import PurePath

from no_comments import (
    caddyfile,
    dockerfile,
    justfile,
    python_source,
    shell,
    sql,
    terraform,
    yaml_source,
)
from no_comments.delimited import (
    Scan,
    scan_alloy,
    scan_css,
    scan_env,
    scan_ignore_list,
    scan_ini,
    scan_json,
    scan_mako,
    scan_markup,
    scan_postgres_conf,
    scan_requirements,
    scan_toml,
)
from no_comments.finding import Finding
from no_comments.pins import pin_pattern

BY_NAME: dict[str, Scan] = {
    ".dockerignore": scan_ignore_list,
    ".editorconfig": scan_ini,
    ".env": scan_env,
    ".gitattributes": scan_ignore_list,
    ".gitignore": scan_ignore_list,
    ".gitleaksignore": scan_ignore_list,
    ".gitmodules": scan_ini,
    ".justfile": justfile.scan,
    ".npmrc": scan_ini,
    ".prettierignore": scan_ignore_list,
    ".sqlfluff": scan_ini,
    ".trivyignore": scan_ignore_list,
    "caddyfile": caddyfile.scan,
    "codeowners": scan_ignore_list,
    "containerfile": dockerfile.scan,
    "dockerfile": dockerfile.scan,
    "justfile": justfile.scan,
    "robots.txt": scan_ignore_list,
}
BY_SUFFIX: dict[str, Scan] = {
    ".alloy": scan_alloy,
    ".bash": shell.scan,
    ".caddyfile": caddyfile.scan,
    ".cfg": scan_ini,
    ".conf": scan_postgres_conf,
    ".css": scan_css,
    ".dockerfile": dockerfile.scan,
    ".dockerignore": scan_ignore_list,
    ".env": scan_env,
    ".hcl": terraform.scan,
    ".html": scan_markup,
    ".ini": scan_ini,
    ".json": scan_json,
    ".just": justfile.scan,
    ".mako": scan_mako,
    ".py": python_source.scan,
    ".pyi": python_source.scan,
    ".sh": shell.scan,
    ".sql": sql.scan,
    ".svg": scan_markup,
    ".tf": terraform.scan,
    ".tfvars": terraform.scan,
    ".toml": scan_toml,
    ".xml": scan_markup,
    ".yaml": yaml_source.scan,
    ".yml": yaml_source.scan,
}
PIP_REQUIREMENTS = re.compile(r"(?:requirements|constraints)\b.*\.txt|.*[-_.]requirements\.txt")
SHEBANG = re.compile(rb"#![ \t]*(\S+)(?:[ \t]+(?:-\S+[ \t]+)*(\S+))?")
GENERATED_NAMES = {".terraform.lock.hcl", "pnpm-lock.yaml", "uv.lock"}
NAMES_WITHOUT_COMMENTS = {
    ".gitkeep",
    ".node-version",
    ".nvmrc",
    ".python-version",
    ".terraform-version",
    "license",
}
SUFFIXES_WITHOUT_COMMENTS = {".md", ".txt"}
BINARY_SUFFIXES = {
    ".gif",
    ".ico",
    ".jpeg",
    ".jpg",
    ".m4a",
    ".mp3",
    ".ogg",
    ".png",
    ".wav",
    ".webp",
    ".woff2",
}
JAVASCRIPT_SUFFIXES = {".cjs", ".cts", ".js", ".jsx", ".mjs", ".mts", ".ts", ".tsx"}
NO_RULE = Finding(1, "no comment rule for this file type")
JAVASCRIPT_NOT_COVERED = Finding(
    1, "JavaScript needs an ESLint comments rule and --javascript-by-eslint"
)


def scan_file(
    path: PurePath, content: bytes, *, javascript_by_eslint: bool = False
) -> list[Finding]:
    name, suffix = path.name.lower(), path.suffix.lower()
    if name in GENERATED_NAMES or suffix in BINARY_SUFFIXES:
        return []
    if suffix in JAVASCRIPT_SUFFIXES:
        return [] if javascript_by_eslint else [JAVASCRIPT_NOT_COVERED]
    scan = _scan_for(name, suffix) or _scan_for_shebang(content)
    if scan is None:
        has_no_syntax = name in NAMES_WITHOUT_COMMENTS or suffix in SUFFIXES_WITHOUT_COMMENTS
        return [] if has_no_syntax else [NO_RULE]
    try:
        text = content.decode()
    except UnicodeDecodeError:
        return [Finding(1, "not UTF-8 text")]
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if scan is yaml_source.scan:
        return yaml_source.scan(text, pin_pattern(path))
    return scan(text)


def _scan_for(name: str, suffix: str) -> Scan | None:
    if name.startswith(".env."):
        return scan_env
    if PIP_REQUIREMENTS.fullmatch(name):
        return scan_requirements
    known = BY_NAME.get(name) or BY_SUFFIX.get(suffix)
    if known is None and name.startswith("dockerfile.") and suffix not in SUFFIXES_WITHOUT_COMMENTS:
        return dockerfile.scan
    return known


def _scan_for_shebang(content: bytes) -> Scan | None:
    shebang = SHEBANG.match(content.split(b"\n", 1)[0])
    if shebang is None:
        return None
    program: bytes = shebang[1].rsplit(b"/", 1)[-1]
    if program == b"env":
        program = shebang[2] or b""
    if program.startswith(b"python"):
        return python_source.scan
    return shell.scan if program.endswith(b"sh") else None

import re
from pathlib import PurePath

REVISION = r"(?P<revision>[0-9a-f]{40})"
NUMBERS = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
ACTION_PIN = re.compile(
    rf"[ ]*(?:- +)?uses: +(?P<repository>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@{REVISION}"
    rf" +# (?P<version>v{NUMBERS})"
)
HOOK_PIN = re.compile(rf"[ ]*(?:- +)?rev: +{REVISION} +# frozen: (?P<version>v?{NUMBERS})")


def is_workflow_or_action(path: PurePath) -> bool:
    is_yaml = path.suffix in {".yml", ".yaml"}
    return is_yaml and (path.parts[:2] == (".github", "workflows") or path.stem == "action")


def pin_pattern(path: PurePath) -> re.Pattern[str] | None:
    if path.parts == (".pre-commit-config.yaml",):
        return HOOK_PIN
    return ACTION_PIN if is_workflow_or_action(path) else None

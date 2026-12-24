import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "tools.json"
SCRIPTS = ("images/build.sh", "tests/image-pipeline.sh")
VERSION = re.compile(r"(?P<prefix>v?)(\d+)\.(\d+)\.(\d+)")
SCRIPT_IMAGE = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9/_-]*):(?P<tag>v?\d+\.\d+\.\d+)@sha256:(?P<sha256>[0-9a-f]{64})"
)


def is_newer(tag: str, than: str) -> bool:
    new, old = VERSION.fullmatch(tag), VERSION.fullmatch(than)
    if new is None or old is None or new["prefix"] != old["prefix"]:
        return False
    return tuple(map(int, new.groups()[1:])) > tuple(map(int, old.groups()[1:]))

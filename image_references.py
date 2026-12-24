import re
import sys
from collections.abc import Iterator
from pathlib import Path, PurePath
from typing import NamedTuple

import yaml

from no_comments.registry import BY_SUFFIX, SUFFIXES_WITHOUT_COMMENTS
from repository_files import listed_files

sys.path.append(str(Path(__file__).resolve().parent / "images"))

from dockerfile import DockerfileError, instructions, words

DIGEST = r"@sha256:[0-9a-f]{64}"
LITERAL = re.compile(rf"(?P<name>[\w.:/\[\]-]+?)(?::[\w.-]+)?(?P<digest>{DIGEST})?", re.ASCII)
REGISTRY = re.compile(r".*[.:A-Z].*|localhost")
DOCKER_HUB = {"docker.io", "index.docker.io", "registry-1.docker.io", "registry.hub.docker.com"}
WRITTEN = re.compile(
    r"docker(?:-image)?://[^\s\"'`,()<>|;}]+"
    rf"|(?<![^\s\"'`=,()<>|;\[])[^\s\"'`=,()<>|;\[]+{DIGEST}\b"
    r"|(?<![\w./@:}-])(?:[\w-]+(?:\.[\w-]+)+(?::\d+)?|[\w-]+:\d+)/[\w./-]+:\w[\w.-]*(?![\w@])"
)
SCHEME = re.compile(r"[a-z-]+://")
MOUNTED = re.compile(r"[=,\"']from=([^,\"']+)", re.IGNORECASE)
NAMED_ELSEWHERE = re.compile(r"|\$\{\w+:?\?[^{}]*\}")
OTHER_TYPES = (BY_SUFFIX.keys() | SUFFIXES_WITHOUT_COMMENTS) - {".dockerfile"}


class UnreadableError(Exception):
    pass


class Image(NamedTuple):
    registry: str
    path: str
    digest: str | None


class Reference(NamedTuple):
    text: str
    line: int


def read_image(text: str) -> Image | None:
    match = LITERAL.fullmatch(text)
    if match is None:
        return None
    registry, slash, path = match["name"].partition("/")
    if not slash or not REGISTRY.fullmatch(registry):
        return Image("docker.io", match["name"], match["digest"])
    registry = registry.lower()
    return Image("docker.io" if registry in DOCKER_HUB else registry, path, match["digest"])


def is_dockerfile(name: str) -> bool:
    path = PurePath(name.lower())
    is_named = "dockerfile" in path.name or "containerfile" in path.name
    return is_named and path.suffix not in OTHER_TYPES


def dockerfile_references(text: str) -> Iterator[Reference]:
    stages: set[str] = set()
    for keyword, start, body in instructions(text):
        arguments = words(body, start)
        if keyword == "ONBUILD":
            arguments = arguments[1:]
        images, stage = [], ""
        for number, (place, quoted) in enumerate(arguments):
            word = quoted.strip("\"'")
            if not word.startswith("--"):
                if keyword == "FROM":
                    images.append((place, word))
                    stage = arguments[-1].text.lower() if arguments[number + 1 :] else ""
                break
            option, _, value = word.partition("=")
            if option == "--from":
                images.append((place, value))
            elif option == "--mount":
                images += [(place, name) for name in MOUNTED.findall(word)]
        for place, image in images:
            name = image.strip("\"'")
            if name.lower() not in stages and not name.isdecimal():
                yield Reference(name, text.count("\n", 0, place) + 1)
        stages |= {stage} - {""}


def yaml_references(text: str, *, is_workflow: bool) -> Iterator[Reference]:
    keys = {"image", "container"} if is_workflow else {"image"}
    pending: list[yaml.Node] = [node for node in yaml.compose_all(text, yaml.SafeLoader) if node]
    seen = set()
    while pending:
        node = pending.pop()
        if id(node) in seen or not isinstance(node, yaml.CollectionNode):
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            pending += node.value
            continue
        for key, value in node.value:
            pending.append(value)
            if not isinstance(key, yaml.ScalarNode) or not isinstance(value, yaml.ScalarNode):
                continue
            line = value.start_mark.line + 1
            if key.value == "dockerfile_inline":
                yield from (Reference(base, line) for base, _ in dockerfile_references(value.value))
            elif key.value in keys and not NAMED_ELSEWHERE.fullmatch(value.value):
                yield Reference(value.value, line)


def image_files(root: Path) -> Iterator[tuple[str, str]]:
    for name in listed_files(root, "--cached", "--others", "--exclude-standard"):
        path = root / name
        is_read = is_dockerfile(name) or path.suffix.lower() in {".bash", ".sh", ".yaml", ".yml"}
        if is_read and path.name != "pnpm-lock.yaml" and path.is_file():
            yield name, path.read_text()


def declared(name: str, text: str) -> list[Reference]:
    try:
        if is_dockerfile(name):
            return list(dockerfile_references(text))
        if name.lower().endswith((".yaml", ".yml")):
            is_workflow = name.startswith(".github/workflows/")
            return list(yaml_references(text, is_workflow=is_workflow))
    except (DockerfileError, yaml.YAMLError) as error:
        raise UnreadableError(f"{name}: cannot be read: {error}") from error
    return []


def written(text: str) -> Iterator[Reference]:
    for number, line in enumerate(text.splitlines(), start=1):
        for match in WRITTEN.finditer(line):
            yield Reference(match[0], number)

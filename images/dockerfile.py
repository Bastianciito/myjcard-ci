import re
from typing import NamedTuple

IMAGE = re.compile(r"(?P<name>[a-z0-9][a-z0-9./_-]*:[\w.-]+)@sha256:[0-9a-f]{64}")
PACKAGE = re.compile(r"(?P<name>[a-z0-9][a-z0-9+.-]+)=(?P<version>\d[\w.+~:-]*)")
KEYWORD = re.compile(r"\s*(?P<keyword>[A-Za-z]+)(?=\s|$)")
HEREDOC = re.compile(
    r"(?<!<)<<(?P<dash>-?)(?P<quote>[\"']?)(?P<end>[A-Za-z_]\w*)(?P=quote)(?=[\s;&|)]|$)"
)
ESCAPE_DIRECTIVE = re.compile(r"#\s*escape\s*=", re.IGNORECASE)
COMMAND = re.compile(r"[^;&|\n()]+")
WORD = re.compile(r"\S+")
INSTALLERS = {"apt", "apt-get", "/usr/bin/apt", "/usr/bin/apt-get"}
OPTIONS_WITH_VALUE = {"-c", "-o", "-t", "--option", "--config-file", "--target-release"}


class DockerfileError(Exception):
    pass


class Word(NamedTuple):
    start: int
    text: str


class Instruction(NamedTuple):
    keyword: str
    start: int
    body: str


class Stage(NamedTuple):
    base: Word
    pins: list[Word]
    skipped: list[str]


class Source:
    def __init__(self, dockerfile: str) -> None:
        self.lines = dockerfile.splitlines(keepends=True)[::-1]
        self.offset = 0

    def line(self) -> str:
        line = self.lines.pop()
        self.offset += len(line)
        return line

    def instruction(self) -> str:
        body = ""
        while self.lines:
            line = self.line()
            content = line.strip()
            if ESCAPE_DIRECTIVE.match(content):
                raise DockerfileError("an escape directive is not supported")
            if not content or content.startswith("#"):
                body += " " * len(line)
                if not body.strip():
                    break
            else:
                body += without_continuation(line)
                if not content.endswith("\\"):
                    break
        return body

    def heredoc(self, end: str, *, has_tabs: bool) -> str:
        body = ""
        while self.lines:
            line = self.line()
            body += without_continuation(line)
            content = line.rstrip("\r\n")
            if (content.lstrip("\t") if has_tabs else content) == end:
                return body
        raise DockerfileError(f"the text that ends with {end} is not closed")


def without_continuation(line: str) -> str:
    content = line.rstrip()
    return content[:-1].ljust(len(line)) if content.endswith("\\") else line


def instructions(dockerfile: str) -> list[Instruction]:
    source = Source(dockerfile)
    found: list[Instruction] = []
    while source.lines:
        start = source.offset
        body = source.instruction()
        if not body.strip():
            continue
        match = KEYWORD.match(body)
        if match is None:
            raise DockerfileError(f"an instruction cannot be read: {body.strip()[:80]}")
        keyword = match["keyword"].upper()
        if keyword in {"ADD", "COPY", "RUN"}:
            texts = [
                source.heredoc(match["end"], has_tabs=bool(match["dash"]))
                for match in HEREDOC.finditer(body)
            ]
            body += "".join(texts)
        found.append(Instruction(keyword, start + match.end(), body[match.end() :]))
    return found


def words(text: str, start: int) -> list[Word]:
    return [Word(start + match.start(), match[0]) for match in WORD.finditer(text)]


def installed(run: Instruction) -> tuple[list[Word], list[str]]:
    pins: list[Word] = []
    skipped: list[str] = []
    if run.body.lstrip().startswith("["):
        return pins, [run.body.strip()] if "apt" in run.body and "=" in run.body else []
    for command in COMMAND.finditer(run.body):
        found = words(command[0], run.start + command.start())
        texts = [word.text for word in found]
        first = next((index for index, text in enumerate(texts) if text in INSTALLERS), None)
        if first is None or "install" not in texts[first:]:
            is_hidden = "apt" in command[0] and "install" in command[0]
            skipped += [text for text in texts if "=" in text] if is_hidden else []
            continue
        previous = "install"
        for word in found[texts.index("install", first) + 1 :]:
            is_option = word.text.startswith("-") or previous in OPTIONS_WITH_VALUE
            previous = word.text
            if is_option or "=" not in word.text:
                continue
            if PACKAGE.fullmatch(word.text):
                pins.append(word)
            else:
                skipped.append(word.text)
    return pins, skipped


def stages(dockerfile: str) -> list[Stage]:
    found: list[Stage] = []
    named: dict[str, Stage] = {}
    for instruction in instructions(dockerfile):
        if instruction.keyword == "FROM":
            parts = [
                word
                for word in words(instruction.body, instruction.start)
                if not word.text.startswith("--")
            ]
            has_name = len(parts) == 3 and parts[1].text.upper() == "AS"
            if len(parts) != 1 and not has_name:
                raise DockerfileError(f"cannot read FROM{instruction.body.rstrip()}")
            parent = named.get(parts[0].text.lower())
            stage = Stage(parent.base, [*parent.pins], [*parent.skipped]) if parent else None
            found.append(stage or Stage(parts[0], [], []))
            if has_name:
                named[parts[2].text.lower()] = found[-1]
        elif instruction.keyword == "RUN" and found:
            pins, skipped = installed(instruction)
            found[-1].pins.extend(pins)
            found[-1].skipped.extend(skipped)
    return found


def final_stage(dockerfile: str) -> Stage:
    found = stages(dockerfile)
    if not found:
        raise DockerfileError("the Dockerfile has no stage")
    if IMAGE.fullmatch(found[-1].base.text) is None:
        raise DockerfileError(f"the final base must be name:tag@digest, not {found[-1].base.text}")
    return found[-1]


def replaced(dockerfile: str, old: str, new: str) -> str:
    places = {
        word.start
        for stage in stages(dockerfile)
        for word in (stage.base, *stage.pins)
        if word.text == old
    }
    if not places:
        raise DockerfileError(f"{old} is not used in the Dockerfile")
    for start in sorted(places, reverse=True):
        dockerfile = f"{dockerfile[:start]}{new}{dockerfile[start + len(old) :]}"
    return dockerfile

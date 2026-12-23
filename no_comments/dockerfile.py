import re

from no_comments import shell
from no_comments.finding import COMMENT, Finding

HEREDOC_WORD = re.compile(r"(?:^|\s)\d*<<(-?)([\"']?)([^\s<\"']+)\2(?=\s|$)")
HEREDOC_INSTRUCTIONS = {"RUN", "COPY", "ADD"}
RUN_SCRIPT = re.compile(r"\s*RUN\s+(?:--\S+\s+)*<<\S+\s*$", re.IGNORECASE)
CONTINUED_LINE = "\\"


def scan(text: str) -> list[Finding]:
    found: list[Finding] = []
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        first_line = index + 1
        instruction: list[str] = []
        while index < len(lines):
            line = lines[index]
            index += 1
            if line.lstrip().startswith("#"):
                found.append(Finding(index, COMMENT))
                instruction.append(CONTINUED_LINE if instruction else "")
            elif instruction and not line.strip():
                instruction.append(CONTINUED_LINE)
            else:
                instruction.append(line)
            if not instruction[-1].rstrip().endswith("\\"):
                break
        header = "\n".join(re.sub(r"\\[ \t]+$", r"\\", line) for line in instruction)
        body, index = _heredoc_bodies(header, lines, index)
        found += shell.scan("\n".join([header, *body]), first_line)
        if body and RUN_SCRIPT.fullmatch(header):
            found += shell.scan("\n".join(body[:-1]), first_line + len(instruction))
    return sorted(set(found))


def _heredoc_bodies(header: str, lines: list[str], index: int) -> tuple[list[str], int]:
    words = header.split(maxsplit=1)
    if not words or words[0].upper() not in HEREDOC_INSTRUCTIONS:
        return [], index
    start = index
    for strips_tabs, _, delimiter in HEREDOC_WORD.findall(header):
        while index < len(lines):
            line = lines[index].lstrip("\t") if strips_tabs else lines[index]
            index += 1
            if line == delimiter:
                break
    return lines[start:index], index

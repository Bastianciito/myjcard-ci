from typing import NamedTuple


class Finding(NamedTuple):
    line: int
    reason: str


COMMENT = "comment"


def comments(lines: set[int]) -> list[Finding]:
    return [Finding(line, COMMENT) for line in sorted(lines)]


def data_block_comments(block: list[str], first_line: int) -> set[int]:
    return {
        first_line + offset
        for offset, line in enumerate(block)
        if line.lstrip().startswith("#") and not (offset == 0 and line.lstrip().startswith("#!"))
    }

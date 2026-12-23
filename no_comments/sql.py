import re

from no_comments.finding import Finding, comments

DOLLAR_QUOTE = re.compile(r"\$(?:[A-Za-z_]\w*)?\$")
STRING = re.compile(r"'(?:''|[^'])*'", re.DOTALL)
ESCAPE_STRING = re.compile(r"'(?:''|\\.|[^'\\])*'", re.DOTALL)
IDENTIFIER = re.compile(r'"(?:""|[^"])*"', re.DOTALL)


def scan(text: str) -> list[Finding]:
    lines, problems = _scan(text, 1)
    return sorted(comments(lines) + problems)


def _scan(text: str, first_line: int) -> tuple[set[int], list[Finding]]:
    lines: set[int] = set()
    problems: list[Finding] = []
    position = 0
    while position < len(text):
        line = first_line + text.count("\n", 0, position)
        character = text[position]
        if text.startswith("--", position):
            lines.add(line)
            end = text.find("\n", position)
            position = len(text) if end < 0 else end
        elif text.startswith("/*", position):
            lines.add(line)
            position = _block_comment_end(text, position)
        elif character in "'\"":
            match = _quoted_pattern(text, position).match(text, position)
            if match is None:
                problems.append(Finding(line, "unterminated quote"))
                position += 1
            else:
                position = match.end()
        elif character == "$" and not _continues_word(text, position):
            position = _dollar_quote(text, position, line, lines)
        else:
            position += 1
    return lines, problems


def _continues_word(text: str, position: int) -> bool:
    previous = text[position - 1 : position]
    return previous.isalnum() or previous in {"_", "$"}


def _quoted_pattern(text: str, position: int) -> re.Pattern[str]:
    if text[position] == '"':
        return IDENTIFIER
    has_escape_prefix = text[position - 1 : position] in {"e", "E"} and not _continues_word(
        text, position - 1
    )
    return ESCAPE_STRING if has_escape_prefix else STRING


def _block_comment_end(text: str, position: int) -> int:
    depth = 0
    for marker in re.compile(r"/\*|\*/").finditer(text, position):
        depth += 1 if marker[0] == "/*" else -1
        if depth == 0:
            return marker.end()
    return len(text)


def _dollar_quote(text: str, position: int, line: int, lines: set[int]) -> int:
    opener = DOLLAR_QUOTE.match(text, position)
    if opener is None:
        return position + 1
    end = text.find(opener[0], opener.end())
    if end < 0:
        return opener.end()
    lines |= _scan(text[opener.end() : end], line)[0]
    return end + len(opener[0])

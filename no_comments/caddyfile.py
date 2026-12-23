import re

from no_comments.finding import Finding, comments, data_block_comments

HEREDOC = re.compile(r"<<([A-Za-z0-9_-]+)\n")


def scan(text: str) -> list[Finding]:
    lines: set[int] = set()
    problems: list[Finding] = []
    position = 0
    while position < len(text):
        line = 1 + text.count("\n", 0, position)
        character = text[position]
        heredoc = HEREDOC.match(text, position)
        if character.isspace():
            position += 1
        elif character == "#" or text.startswith("\\#", position):
            lines.add(line)
            end = text.find("\n", position)
            position = len(text) if end < 0 else end
        elif character in '"`':
            pattern = r'"(?:\\.|[^"\\])*"' if character == '"' else r"`[^`]*`"
            quoted = re.compile(pattern, re.DOTALL).match(text, position)
            if quoted is None:
                problems.append(Finding(line, "unterminated quote"))
            position = quoted.end() if quoted else position + 1
        elif heredoc:
            closing = re.compile(rf"^[ \t]*{re.escape(heredoc[1])}(?=\s|$)", re.MULTILINE)
            end_marker = closing.search(text, heredoc.end())
            if end_marker is None:
                problems.append(Finding(line, "unterminated heredoc"))
            end = end_marker.start() if end_marker else len(text)
            lines |= data_block_comments(text[heredoc.end() : end].split("\n"), line + 1)
            position = end_marker.end() if end_marker else end
        else:
            while position < len(text) and not text[position].isspace():
                position += 1
    return sorted(comments(lines) + problems)

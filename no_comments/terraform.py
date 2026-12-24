import re

from no_comments.finding import Finding, comments, data_block_comments

HEREDOC = re.compile(r"<<-?([A-Za-z_][\w-]*)[ \t]*\n")


def scan(text: str) -> list[Finding]:
    scanner = Scanner(text, 1)
    scanner.code(None)
    return sorted(comments(scanner.lines) + scanner.problems)


class Scanner:
    def __init__(self, text: str, first_line: int) -> None:
        self.text = text
        self.first_line = first_line
        self.position = 0
        self.lines: set[int] = set()
        self.problems: list[Finding] = []

    def _line(self) -> int:
        return self.first_line + self.text.count("\n", 0, self.position)

    def _starts(self, *prefixes: str) -> bool:
        return self.text.startswith(prefixes, self.position)

    def code(self, closer: str | None) -> None:
        depth = 0
        while self.position < len(self.text):
            character = self.text[self.position]
            heredoc = HEREDOC.match(self.text, self.position)
            if self._starts("#", "//"):
                self.lines.add(self._line())
                end = self.text.find("\n", self.position)
                self.position = len(self.text) if end < 0 else end
            elif self._starts("/*"):
                self.lines.add(self._line())
                end = self.text.find("*/", self.position + 2)
                self.position = len(self.text) if end < 0 else end + 2
            elif heredoc:
                self._heredoc(heredoc)
            elif character == '"':
                self._string()
            elif character == closer and depth == 0:
                self.position += 1
                return
            else:
                depth += {"{": 1, "}": -1}.get(character, 0)
                self.position += 1

    def template(self, quote: str | None) -> bool:
        while self.position < len(self.text):
            if quote and self._starts(quote):
                self.position += 1
                return True
            if self._starts("$${", "%%{"):
                self.position += 3
            elif self._starts("${", "%{"):
                self.position += 2
                self.code("}")
            elif quote and self._starts("\\"):
                self.position += 2
            else:
                self.position += 1
        return quote is None

    def _string(self) -> None:
        line = self._line()
        self.position += 1
        if not self.template('"'):
            self.problems.append(Finding(line, "unterminated quote"))

    def _heredoc(self, opener: re.Match[str]) -> None:
        opening_line = self._line()
        closing = re.compile(rf"^[ \t]*{re.escape(opener[1])}[ \t]*$", re.MULTILINE)
        end = closing.search(self.text, opener.end())
        if end is None:
            self.problems.append(Finding(opening_line, "unterminated heredoc"))
        body = self.text[opener.end() : end.start() if end else len(self.text)]
        self.lines |= data_block_comments(body.split("\n"), opening_line + 1)
        nested = Scanner(body, opening_line + 1)
        nested.template(None)
        self.lines |= nested.lines
        self.position = end.end() if end else len(self.text)

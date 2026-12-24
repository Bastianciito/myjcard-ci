import re
import textwrap

from no_comments import shell
from no_comments.finding import Finding, comments, data_block_comments

BLANKS = " \t"
PLAIN_SCALAR_PREFIX = re.compile(r"[ ]*((?:[-?][ ]+)*)(.*)", re.DOTALL)
DOCUMENT_MARKERS = ("---", "...", "%")
SHELL_KEYS = {"run", "script"}
BLOCK_HEADER = re.compile(r"[|>](?:[+-]?[1-9]?|[1-9][+-])(?=[ \t]*(?:$|[ \t]#))", re.MULTILINE)
BLOCK_KEY = re.compile(r"([\w.-]+)[\"']?[ \t]*:[ \t]*(?:[!&][^ \t]+[ \t]+)*$")


def scan(text: str, pin: re.Pattern[str] | None = None) -> list[Finding]:
    scanner = Scanner(text, pin)
    scanner.run()
    return sorted(comments(scanner.lines) + scanner.problems)


class Scanner:
    def __init__(self, text: str, pin: re.Pattern[str] | None) -> None:
        self.text = text
        self.pin = pin
        self.position = 0
        self.lines: set[int] = set()
        self.problems: list[Finding] = []
        self.flow_depth = 0
        self.at_value_start = True
        self.plain_scalar_parent: int | None = None

    def run(self) -> None:
        while self.position < len(self.text):
            self._step()

    def _line(self) -> int:
        return 1 + self.text.count("\n", 0, self.position)

    def _line_start(self) -> int:
        return self.text.rfind("\n", 0, self.position) + 1

    def _line_end(self) -> int:
        end = self.text.find("\n", self.position)
        return len(self.text) if end < 0 else end

    def _step(self) -> None:
        character = self.text[self.position]
        previous = self.text[self.position - 1] if self.position else "\n"
        if character == "\n":
            self.position += 1
            self._line_break()
        elif character in BLANKS:
            self.position += 1
        elif character == "#" and previous in " \t\n":
            if not self._names_a_pin():
                self.lines.add(self._line())
            self.position = self._line_end()
        elif self.at_value_start:
            self._value_start(character)
        else:
            self._inside_value(character)

    def _names_a_pin(self) -> bool:
        line = self.text[self._line_start() : self._line_end()]
        return self.pin is not None and self.pin.fullmatch(line) is not None

    def _line_break(self) -> None:
        if self.flow_depth:
            return
        rest = self.text[self.position :].lstrip("\n \t")
        content = len(self.text) - len(rest)
        indent = content - (self.text.rfind("\n", 0, content) + 1)
        parent = self.plain_scalar_parent
        continues = parent is not None and indent > parent and not rest.startswith("#")
        self.at_value_start = not continues
        if not continues:
            self.plain_scalar_parent = None

    def _begin_plain_scalar(self) -> None:
        self.at_value_start = False
        before = self.text[self._line_start() : self.position]
        prefix = PLAIN_SCALAR_PREFIX.fullmatch(before)
        if self.flow_depth or prefix is None or self._starts_document_marker(before):
            return
        dashes, key = prefix[1], prefix[2]
        if ":" in key:
            self.plain_scalar_parent = prefix.start(2)
        elif dashes:
            self.plain_scalar_parent = prefix.start(1) + len(dashes.rstrip()) - 1
        else:
            self.plain_scalar_parent = prefix.end(1) - 1

    def _starts_document_marker(self, before: str) -> bool:
        return not before and self.text.startswith(DOCUMENT_MARKERS, self.position)

    def _value_start(self, character: str) -> None:
        header = BLOCK_HEADER.match(self.text, self.position)
        if character in "\"'":
            self._quoted(character)
        elif character in "!&":
            self._skip_word()
        elif header and self.flow_depth == 0:
            self._block(header)
        elif character in "-?" and self._followed_by_space():
            self.position += 1
        else:
            self._begin_plain_scalar()
            self._inside_value(character)

    def _inside_value(self, character: str) -> None:
        starts_flow = character in "[{" and (self.flow_depth > 0 or self._opens_value())
        if starts_flow:
            self.flow_depth += 1
            self.plain_scalar_parent = None
            self.at_value_start = True
        elif character in "]}" and self.flow_depth:
            self.flow_depth -= 1
            self.at_value_start = False
        elif (character == "," and self.flow_depth) or (
            character == ":" and (self._followed_by_space() or self._ends_json_key())
        ):
            self.at_value_start = True
            self.plain_scalar_parent = None
        self.position += 1

    def _opens_value(self) -> bool:
        before = self.text[self._line_start() : self.position]
        return re.search(r"(?:^|: |:\t|- |\? )[ \t]*(?:[!&][^ \t]+[ \t]+)*$", before) is not None

    def _followed_by_space(self) -> bool:
        return self.text[self.position + 1 : self.position + 2] in {"", " ", "\t", "\n"}

    def _ends_json_key(self) -> bool:
        return self.flow_depth > 0 and self.text[self.position - 1] in "\"'"

    def _skip_word(self) -> None:
        while self.position < len(self.text) and self.text[self.position] not in " \t\n":
            self.position += 1

    def _quoted(self, quote: str) -> None:
        pattern = r'"(?:\\.|[^"\\])*"' if quote == '"' else r"'(?:''|[^'])*'"
        match = re.compile(pattern, re.DOTALL).match(self.text, self.position)
        if match is None:
            self.problems.append(Finding(self._line(), "unterminated quote"))
            self.position = self._line_end()
            return
        self.position = match.end()
        self.at_value_start = False

    def _block(self, header: re.Match[str]) -> None:
        opening_line = self.text[self._line_start() : self.position]
        key = BLOCK_KEY.search(opening_line)
        rest = self.text[header.end() : self._line_end()]
        if rest.strip():
            self.lines.add(self._line())
        self.position = min(self._line_end() + 1, len(self.text))
        first_line = self._line()
        body = self._block_body(len(opening_line) - len(opening_line.lstrip(" ")))
        if key and key[1] in SHELL_KEYS:
            source = textwrap.dedent("\n".join(body))
            found = shell.scan(source, first_line)
            self.lines |= {item.line for item in found if item.reason == "comment"}
            self.problems += [item for item in found if item.reason != "comment"]
        else:
            self.lines |= data_block_comments(body, first_line)
        self.at_value_start = True

    def _block_body(self, parent_indent: int) -> list[str]:
        body: list[str] = []
        indent = None
        while self.position < len(self.text):
            line = self.text[self.position : self._line_end()]
            if line.strip():
                width = len(line) - len(line.lstrip(" "))
                if indent is None:
                    if width <= parent_indent:
                        break
                    indent = width
                if width < indent:
                    break
            body.append(line)
            self.position = min(self._line_end() + 1, len(self.text))
        return body

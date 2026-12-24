import re
from typing import NamedTuple

from no_comments.finding import Finding, comments, data_block_comments

BLANKS = " \t"
WORD_ENDS = " \t\n;&|()<>"
EXTGLOB_OPERATORS = "?*+@"
PATTERN_OPERATORS = {"=", "==", "!=", "=~"}
KEEPS_COMMAND_POSITION = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "time"}
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^]]*\])?\+?=")
PARAMETER = re.compile(r"[#!]?(?:\w+|[@*#?$!-])(?:\[[^]]*\])?")


class Heredoc(NamedTuple):
    delimiter: str
    strips_tabs: bool
    is_quoted: bool


def scan(text: str, first_line: int = 1) -> list[Finding]:
    scanner = Scanner(text, first_line)
    scanner.run()
    return sorted(comments(scanner.lines) + scanner.problems)


class Scanner:
    def __init__(self, text: str, first_line: int) -> None:
        self.text = text
        self.position = 0
        self.first_line = first_line
        self.lines: set[int] = set()
        self.problems: list[Finding] = []
        self.pending: list[Heredoc] = []
        self.not_arithmetic: set[int] = set()

    def run(self) -> None:
        if self.text.startswith("#!"):
            self._skip_to_line_end()
        self._code(None)
        self._expect_no_pending_heredoc()

    def run_heredoc_body(self) -> None:
        while self.position < len(self.text):
            self._expansion_or_character()

    def _line(self, position: int | None = None) -> int:
        end = self.position if position is None else position
        return self.first_line + self.text.count("\n", 0, end)

    def _peek(self, offset: int = 0) -> str:
        index = self.position + offset
        return self.text[index : index + 1]

    def _starts(self, prefix: str) -> bool:
        return self.text.startswith(prefix, self.position)

    def _skip_to_line_end(self) -> None:
        end = self.text.find("\n", self.position)
        self.position = len(self.text) if end < 0 else end

    def _unterminated(self, start: int, what: str) -> None:
        self.problems.append(Finding(self._line(start), f"unterminated {what}"))

    def _expect_no_pending_heredoc(self) -> None:
        if self.pending:
            self._unterminated(self.position, "heredoc")

    def _code(self, closer: str | None, *, in_conditional: bool = False) -> None:
        start = self.position
        words = WordTracker(in_conditional=in_conditional)
        while self.position < len(self.text):
            character = self._peek()
            if character == ")":
                words.end_word()
                self.position += 1
                if closer is not None and not words.open_cases:
                    return
                words.end_command()
            elif character == "\\":
                if self._peek(1) != "\n":
                    words.add(character)
                self.position += 2
            elif character == "#" and words.at_word_start:
                self.lines.add(self._line())
                self._skip_to_line_end()
            elif character == "(":
                self._parenthesis(words)
            elif character in WORD_ENDS:
                self._separator(character, words)
            else:
                words.add(character)
                self._quoted_or_character()
        if closer is not None:
            self._unterminated(start, "command substitution or subshell")

    def _separator(self, character: str, words: "WordTracker") -> None:
        if character in BLANKS:
            words.end_word()
            self.position += 1
        elif character in "<>":
            words.end_word()
            self._redirection(words)
        else:
            words.end_command()
            self.position += 1
            if character == "\n":
                self._heredoc_bodies()

    def _parenthesis(self, words: "WordTracker") -> None:
        previous = self.text[self.position - 1 : self.position]
        is_extended_glob = not words.at_word_start and previous in EXTGLOB_OPERATORS
        if is_extended_glob or words.expects_pattern:
            self._extended_glob()
            words.add("(")
            return
        words.end_word()
        if not (self._starts("((") and self._arithmetic(2)):
            self.position += 1
            self._code(")", in_conditional=words.in_conditional)
        words.end_command()

    def _extended_glob(self) -> None:
        start = self.position
        depth = 0
        while self.position < len(self.text):
            character = self._peek()
            if character == "\\":
                self.position += 2
                continue
            if character in "()":
                depth += 1 if character == "(" else -1
                self.position += 1
                if depth == 0:
                    return
                continue
            self._quoted_or_character()
        self._unterminated(start, "pattern")

    def _redirection(self, words: "WordTracker") -> None:
        if self._starts("<<<"):
            self.position += 3
        elif self._starts("<<"):
            self.position += 2
            self._heredoc_opener()
            words.add("<")
        else:
            self.position += 1

    def _heredoc_opener(self) -> None:
        strips_tabs = self._peek() == "-"
        self.position += int(strips_tabs)
        while self._peek() and self._peek() in BLANKS:
            self.position += 1
        delimiter = ""
        is_quoted = False
        while self._peek() and self._peek() not in WORD_ENDS:
            character = self._peek()
            self.position += 1
            if character == "\\":
                is_quoted = True
                delimiter += self._peek()
                self.position += 1
            elif character in "'\"":
                is_quoted = True
                end = self.text.find(character, self.position)
                end = len(self.text) if end < 0 else end
                delimiter += self.text[self.position : end]
                self.position = end + 1
            else:
                delimiter += character
        if delimiter or is_quoted:
            self.pending.append(Heredoc(delimiter, strips_tabs, is_quoted))

    def _heredoc_bodies(self) -> None:
        while self.pending:
            heredoc = self.pending[0]
            first_line = self._line()
            body = []
            while True:
                if self.position >= len(self.text):
                    return
                start = self.position
                self._skip_to_line_end()
                line = self.text[start : self.position]
                self.position += 1
                candidate = line.lstrip("\t") if heredoc.strips_tabs else line
                if candidate == heredoc.delimiter:
                    break
                body.append(line)
            self.pending.pop(0)
            self.lines |= data_block_comments(body, first_line)
            if not heredoc.is_quoted:
                self._nested("\n".join(body), first_line, is_heredoc_body=True)

    def _nested(self, text: str, first_line: int, *, is_heredoc_body: bool = False) -> None:
        scanner = Scanner(text, first_line)
        if is_heredoc_body:
            scanner.run_heredoc_body()
        else:
            scanner.run()
        self.lines |= scanner.lines
        self.problems += scanner.problems

    def _quoted_or_character(self) -> None:
        character = self._peek()
        if character == "'":
            self._single_quotes()
        elif character == '"':
            self._double_quotes()
        else:
            self._expansion_or_character(is_quoted=False)

    def _expansion_or_character(self, *, is_quoted: bool = True) -> None:
        character = self._peek()
        if character == "`":
            self._backticks(is_quoted=is_quoted)
        elif character == "$":
            self._dollar(is_quoted=is_quoted)
        else:
            self.position += 2 if character == "\\" else 1

    def _single_quotes(self) -> None:
        end = self.text.find("'", self.position + 1)
        if end < 0:
            self._unterminated(self.position, "single quote")
            end = len(self.text)
        self.position = end + 1

    def _ansi_quotes(self) -> None:
        start = self.position
        self.position += 2
        while self.position < len(self.text):
            character = self._peek()
            self.position += 2 if character == "\\" else 1
            if character == "'":
                return
        self._unterminated(start, "single quote")

    def _double_quotes(self) -> None:
        start = self.position
        self.position += 1
        while self.position < len(self.text):
            if self._peek() == '"':
                self.position += 1
                return
            self._expansion_or_character()
        self._unterminated(start, "double quote")

    def _backticks(self, *, is_quoted: bool) -> None:
        start = self.position
        escapable = '$`\\"' if is_quoted else "$`\\"
        command = ""
        self.position += 1
        while self.position < len(self.text):
            character = self._peek()
            if character == "`":
                self.position += 1
                self._nested(command, self._line(start))
                return
            if character == "\\" and self._peek(1) and self._peek(1) in escapable:
                self.position += 1
                character = self._peek()
            command += character
            self.position += 1
        self._unterminated(start, "backtick")

    def _dollar(self, *, is_quoted: bool) -> None:
        if self._starts("$'") and not is_quoted:
            self._ansi_quotes()
        elif self._starts("$(("):
            if not self._arithmetic(3):
                self.position += 2
                self._code(")")
        elif self._starts("$("):
            self.position += 2
            self._code(")")
        elif self._starts("${"):
            self._parameter(is_quoted=is_quoted)
        elif self._starts("$#"):
            self.position += 2
        else:
            self.position += 1

    def _parameter(self, *, is_quoted: bool) -> None:
        start = self.position
        self.position += 2
        name = PARAMETER.match(self.text, self.position)
        if name:
            self.position = name.end()
        keeps_single_quotes = is_quoted and self._peek() != "" and self._peek() in ":-=+?"
        while self.position < len(self.text):
            character = self._peek()
            if character == "}":
                self.position += 1
                return
            if character == "'" and keeps_single_quotes:
                self.position += 1
            else:
                self._quoted_or_character()
        self._unterminated(start, "parameter expansion")

    def _arithmetic(self, opener_length: int) -> bool:
        if self.position in self.not_arithmetic:
            return False
        saved = (self.position, set(self.lines), list(self.problems), list(self.pending))
        self.position += opener_length
        depth = 0
        while self.position < len(self.text):
            character = self._peek()
            if character == ")" and depth == 0:
                if self._peek(1) == ")":
                    self.position += 2
                    return True
                break
            depth += {"(": 1, ")": -1}.get(character, 0)
            self._quoted_or_character()
        self.position, self.lines, self.problems, self.pending = saved
        self.not_arithmetic.add(self.position)
        return False


class WordTracker:
    def __init__(self, *, in_conditional: bool = False) -> None:
        self.word = ""
        self.last_word = ""
        self.in_conditional = in_conditional
        self.at_command = True
        self.open_cases = 0

    @property
    def at_word_start(self) -> bool:
        return self.word == ""

    @property
    def expects_pattern(self) -> bool:
        continues_word = not self.at_word_start or self.last_word in PATTERN_OPERATORS
        return self.in_conditional and continues_word

    def add(self, character: str) -> None:
        self.word += character

    def end_word(self) -> None:
        word, self.word = self.word, ""
        if not word:
            return
        self.last_word = word
        if word == "]]" or (word == "[[" and self.at_command):
            self.in_conditional = word == "[["
        if self.at_command and word == "case":
            self.open_cases += 1
        elif self.at_command and word == "esac" and self.open_cases:
            self.open_cases -= 1
        opens_patterns = self.open_cases > 0 and word == "in"
        keeps = word in KEEPS_COMMAND_POSITION or ASSIGNMENT.match(word) is not None
        self.at_command = opens_patterns or (self.at_command and keeps)

    def end_command(self) -> None:
        self.end_word()
        self.last_word = ""
        self.at_command = True

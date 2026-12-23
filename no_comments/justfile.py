import re
import textwrap

from no_comments import python_source, shell
from no_comments.finding import COMMENT, Finding, data_block_comments

STRING = re.compile(
    r'"""(?:\\.|[^\\])*?"""'
    r"|'''.*?'''"
    r"|```.*?```"
    r'|"(?:\\.|[^"\\])*"'
    r"|'[^']*'"
    r"|`[^`]*`",
    re.DOTALL,
)
INTERPOLATION = re.compile(r"\{\{\{\{|\{\{(?:\"[^\"]*\"|'[^']*'|[^\"'}]|\}(?!\}))*\}\}", re.DOTALL)
RECIPE_COLON = re.compile(r":(?!=)")
SCRIPT_ATTRIBUTE = re.compile(r"^\[.*\bscript\b(?:\((.*)\))?", re.MULTILINE)
SHELL_INTERPRETER = re.compile(r"\b(?:ba|da|k|z)?sh\b")


def scan(text: str) -> list[Finding]:
    found: list[Finding] = []
    position = 0
    attributes = ""
    while position < len(text):
        statement, end = _statement(text, position, found)
        source, position = text[position:end], end
        if statement.startswith("["):
            attributes += source
            continue
        if _is_recipe_header(statement):
            first_line = 1 + text.count("\n", 0, position)
            body, position = _recipe_body(text, position)
            found += _scan_body(body, first_line, attributes)
        if statement.strip():
            attributes = ""
    return sorted(set(found))


def _statement(text: str, position: int, found: list[Finding]) -> tuple[str, int]:
    code = ""
    depth = 0
    while position < len(text):
        character = text[position]
        line = 1 + text.count("\n", 0, position)
        string = STRING.match(text, position)
        if string:
            if string[0].startswith("`"):
                fence = 3 if string[0].startswith("```") else 1
                found += shell.scan(string[0][fence:-fence], line)
            code += "''" + "\n" * string[0].count("\n")
            position = string.end()
            continue
        if character in "\"'`":
            found.append(Finding(line, "unterminated quote"))
        if character == "#":
            if not (position == 0 and text.startswith("#!")):
                found.append(Finding(line, COMMENT))
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline
            continue
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(character, 0)
        position += 1
        if character == "\n" and depth <= 0 and not code.endswith("\\"):
            break
        code += character
    return code, position


def _is_recipe_header(statement: str) -> bool:
    is_indented = statement[:1] in {" ", "\t"}
    return not is_indented and RECIPE_COLON.search(statement) is not None


def _recipe_body(text: str, position: int) -> tuple[list[str], int]:
    body = []
    while position < len(text):
        newline = text.find("\n", position)
        end = len(text) if newline < 0 else newline
        line = text[position:end]
        if line.strip() and line[0] not in " \t":
            break
        body.append(line)
        position = end + 1
    return body, min(position, len(text))


def _scan_body(body: list[str], first_line: int, attributes: str) -> list[Finding]:
    source = INTERPOLATION.sub(_placeholder, textwrap.dedent("\n".join(body)))
    attribute = SCRIPT_ATTRIBUTE.search(attributes)
    if source.startswith("#!") or attribute:
        interpreter = source.split("\n")[0] if source.startswith("#!") else "sh"
        if attribute and attribute[1]:
            interpreter = attribute[1]
        return _scan_script(source, first_line, interpreter)
    return _scan_recipe_lines(source.split("\n"), first_line)


def _placeholder(interpolation: re.Match[str]) -> str:
    return "x" + "\\\n" * interpolation[0].count("\n")


def _scan_script(source: str, first_line: int, interpreter: str) -> list[Finding]:
    if SHELL_INTERPRETER.search(interpreter):
        return shell.scan(source, first_line)
    if "python" in interpreter:
        return [
            Finding(item.line + first_line - 1, item.reason) for item in python_source.scan(source)
        ]
    lines = data_block_comments(source.split("\n"), first_line)
    return [Finding(line, COMMENT) for line in lines]


def _scan_recipe_lines(lines: list[str], first_line: int) -> list[Finding]:
    found: list[Finding] = []
    index = 0
    while index < len(lines):
        start = index
        while lines[index].endswith("\\") and index + 1 < len(lines):
            index += 1
        index += 1
        command = "\n".join(lines[start:index]).lstrip(" \t@-?")
        found += shell.scan(f" {command}", first_line + start)
    return found

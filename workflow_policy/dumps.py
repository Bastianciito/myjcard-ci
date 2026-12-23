import re

COMMAND_START = r"(?:^|[;&|(){}`]|\b(?:then|do|else|sudo|exec|command)\b|!)[ \t]*"
COMMAND_END = r"(?=[ \t]*(?:$|[;&|)}`<>]))"
OPTIONS = r"(?:[ \t]+-[^ \t;&|)]+)*"

DUMP_PATTERNS = {
    "prints the environment": re.compile(
        rf"{COMMAND_START}(?:/usr/bin/)?env{OPTIONS}{COMMAND_END}"
        rf"|\bprintenv\b"
        rf"|{COMMAND_START}(?:export|set|declare|typeset|local|readonly){COMMAND_END}"
        rf"|{COMMAND_START}(?:export|readonly)[ \t]+-p\b"
        rf"|{COMMAND_START}(?:declare|typeset)[ \t]+-[a-zA-Z]*[px]{COMMAND_END}"
        r"|/proc/[^/ \t]+/environ\b"
        r"|\b(?:os\.environ|process\.env)\b(?![\[.]|\.get)",
        re.MULTILINE,
    ),
    "traces every command": re.compile(
        r"\bset[ \t]+(?:-[a-zA-Z]+[ \t]+)*-[a-wyzA-Z]*x"
        r"|\b(?:ba|da|z)?sh[ \t]+(?:-[a-zA-Z]+[ \t]+)*-[a-wyzA-Z]*x"
        r"|\bxtrace\b"
    ),
    "prints configuration": re.compile(
        r"\bcompose\b[^\n;&|]*[ \t]config\b(?![^\n;&|]*[ \t](?:--quiet|-q)\b)"
        r"|\bgit\b[^\n;&|]*\bconfig\b[^\n;&|]*[ \t](?:--list|-l|list)\b"
        r"|\b(?:cat|less|more|head|tail|base64|xxd|od|strings|tee|nl|tac)\b[^\n;&|]*"
        r"(?:\.env\b|\.docker/config\.json|\.netrc|\.npmrc|\.gitconfig|\.git/config)"
        r"|\b(?:npm|pnpm)[ \t]+config[ \t]+(?:list|ls)\b"
        r"|\bsops\b[^\n;&|]*(?:--decrypt|-d|[ \t]decrypt)\b"
    ),
}

CONTEXT_DUMP = re.compile(
    r"\btojson\(\s*(?:github|env|secrets|vars|job|steps|runner|needs|inputs|matrix|strategy)"
    r"(?:\.(?:event|token))?\s*\)",
    re.IGNORECASE,
)


def dumps_in_script(script: str) -> list[str]:
    joined = script.replace("\\\n", " ")
    return [reason for reason, pattern in DUMP_PATTERNS.items() if pattern.search(joined)]


def dumps_context(expression: str) -> bool:
    return CONTEXT_DUMP.search(expression) is not None

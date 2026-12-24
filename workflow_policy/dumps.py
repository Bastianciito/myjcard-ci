import re

COMMAND_START = (
    r"(?:^|[;&|(){}`]|\b(?:then|do|else|sudo|exec|command)\b|!"
    r"|\b\w*sh[ \t]+-[a-z]*c[ \t]+[\"']?)[ \t]*"
)
COMMAND_END = r"(?=[ \t]*(?:$|[;&|)}`<>\"']))"
ENV_ARGUMENTS = r"(?:[ \t]+(?:-u[ \t]+\S+|-(?!u[ \t])[^ \t;&|)\"']+|\w+=[^ \t;&|)]*))*"
MASKED_VARIABLE = r"\$\{?!?\w*(?:TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|API_?KEY)"

DUMP_PATTERNS = {
    "prints the environment": re.compile(
        rf"{COMMAND_START}(?:/usr/bin/)?env{ENV_ARGUMENTS}{COMMAND_END}"
        rf"|\bprintenv\b"
        rf"|\bcompgen[ \t]+-[a-z]*[ev]"
        rf"|{COMMAND_START}(?:export|set|declare|typeset|local|readonly){COMMAND_END}"
        rf"|{COMMAND_START}(?:export|readonly)[ \t]+-p\b"
        rf"|{COMMAND_START}(?:declare|typeset)[ \t]+-[a-zA-Z]*[px]{COMMAND_END}"
        r"|/proc/[^/ \t]+/environ\b"
        r"|\bos\.environ\b(?!\[|\.get\b)"
        r"|\bprocess\.env\b(?![\[.])",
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
        r"(?:\.env\b|\.docker/config\.json|\.netrc|\.npmrc|\.gitconfig|\.git/config"
        r"|GITHUB_EVENT_PATH)"
        r"|\b(?:npm|pnpm)[ \t]+config[ \t]+(?:list|ls)\b"
        r"|\bsops\b[^\n;&|]*(?:--decrypt|-d|[ \t]decrypt)\b"
    ),
    "encodes a secret, which hides it from masking": re.compile(
        rf"{MASKED_VARIABLE}[^\n;]*\|[ \t]*(?:base64|base32|xxd|od|hexdump|rev|openssl)\b"
        rf"|\b(?:base64|base32|xxd|od|hexdump|rev)\b[^\n;|]*<<<[^\n;]*{MASKED_VARIABLE}",
        re.IGNORECASE,
    ),
}

CONTEXT_DUMP = re.compile(
    r"\btojson\(\s*(?:github|env|secrets|vars|job|steps|runner|needs|inputs|matrix|strategy)"
    r"(?:\.(?:event|token))?\s*\)",
    re.IGNORECASE,
)


def dumps_in_script(script: str) -> list[str]:
    return [reason for reason, pattern in DUMP_PATTERNS.items() if pattern.search(script)]


def dumps_context(expression: str) -> bool:
    return CONTEXT_DUMP.search(expression) is not None

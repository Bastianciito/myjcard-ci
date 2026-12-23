import ast
import io
import re
import tokenize

from no_comments.finding import COMMENT, Finding

PRAGMA = (
    r"#\s?(?:noqa: [A-Z]+[0-9]+(?:, ?[A-Z]+[0-9]+)*|type: ignore\[[a-z0-9-]+(?:, ?[a-z0-9-]+)*\])"
)
PRAGMAS = re.compile(rf"{PRAGMA}(?:\s+{PRAGMA})*")


def scan(text: str) -> list[Finding]:
    try:
        tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (SyntaxError, tokenize.TokenError, ValueError) as error:
        return [Finding(getattr(error, "lineno", None) or 1, "Python source cannot be parsed")]
    found = [
        Finding(token.start[0], COMMENT)
        for token in tokens
        if token.type == tokenize.COMMENT and not _is_allowed(token)
    ]
    found += [
        Finding(node.lineno, "docstring or string statement")
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and _is_string(node.value)
    ]
    return sorted(found)


def _is_allowed(token: tokenize.TokenInfo) -> bool:
    is_shebang = token.start == (1, 0) and token.string.startswith("#!")
    return is_shebang or PRAGMAS.fullmatch(token.string) is not None


def _is_string(node: ast.expr) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str | bytes)
    )

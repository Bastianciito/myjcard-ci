import re
from collections.abc import Callable

from no_comments.finding import Finding, comments

Scan = Callable[[str], list[Finding]]

DOUBLE_QUOTED_LINE = r'"(?:\\.|[^"\\\n])*"'
SLASH_COMMENT = r"//[^\n]*|/\*.*?(?:\*/|\Z)"


def _scanner(strings: str, comment: str) -> Scan:
    token = re.compile(rf"(?:{strings})|(?P<comment>{comment})", re.DOTALL | re.MULTILINE)

    def scan(text: str) -> list[Finding]:
        return comments(
            {
                1 + text.count("\n", 0, match.start("comment"))
                for match in token.finditer(text)
                if match["comment"] is not None
            }
        )

    return scan


scan_json = _scanner(DOUBLE_QUOTED_LINE, SLASH_COMMENT)
scan_alloy = _scanner(rf"{DOUBLE_QUOTED_LINE}|`[^`]*`", SLASH_COMMENT)
scan_css = _scanner(rf"{DOUBLE_QUOTED_LINE}|'(?:\\.|[^'\\\n])*'", r"/\*.*?(?:\*/|\Z)")
scan_toml = _scanner(
    rf'"""(?:\\.|[^\\])*?"""|\'\'\'.*?\'\'\'|{DOUBLE_QUOTED_LINE}|\'[^\'\n]*\'', r"#[^\n]*"
)
scan_postgres_conf = _scanner(r"'(?:''|\\.|[^'\\\n])*'", r"#[^\n]*")
scan_env = _scanner(
    r'(?<==)"(?:\\.|[^"\\])*"' r"|(?<==)'[^']*'", r"^[ \t]*#[^\n]*|(?<=[ \t])#[^\n]*"
)
scan_ini = _scanner(r"(?!)", r"^[ \t]*[#;][^\n]*|(?<=[ \t])#[^\n]*")
scan_ignore_list = _scanner(r"(?!)", r"^[ \t]*#[^\n]*")
scan_requirements = _scanner(r"(?!)", r"^[ \t]*#[^\n]*|(?<=[ \t])#[^\n]*")
scan_mako = _scanner(
    rf"{DOUBLE_QUOTED_LINE}|'(?:\\.|[^'\\\n])*'",
    r"^[ \t]*#[^\n]*|(?<=[ \t])#[^\n]*|<%doc>.*?(?:</%doc>|\Z)",
)
scan_markup = _scanner(r"(?!)", r"<!--.*?(?:-->|\Z)")

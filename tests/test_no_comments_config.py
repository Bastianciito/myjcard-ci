from pathlib import Path

import pytest

from no_comments.registry import scan_file


def lines(name: str, text: str) -> list[int]:
    found = scan_file(Path(name), text.encode())
    assert {item.reason for item in found} <= {"comment"}
    return [item.line for item in found]


def reasons(name: str, text: str) -> list[str]:
    return [item.reason for item in scan_file(Path(name), text.encode())]


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("a.yaml", "key: value\n  # whole line\n", [2]),
        ("a.yml", "key: value # trailing\n", [1]),
        ("a.yaml", "#  image: caddy\n", [1]),
        ("a.yaml", "summary: it's a deck  # note\n", [1]),
        ("a.yaml", 'summary: don\'t "x # y"\n', [1]),
        ("a.yaml", "a: 'x' # c\n", [1]),
        ("a.yaml", "a: [1, 2] # c\n", [1]),
        ("a.yaml", "a: [\n  1, # c\n]\n", [2]),
        ("a.yaml", "a: | # c\n  text\n", [1]),
        ("a.yaml", "a: |\n  text\n# c\nb: 1\n", [3]),
        ("a.yaml", "a: |\n  it's\n  # c\nb: 1 # d\n", [3, 4]),
        ("a.yaml", "a:\n  - b: >-\n      text\n    c: 1 # d\n", [4]),
        ("a.yaml", "- run: |\n    echo it\\'s # c\n    # d\n", [2, 3]),
        ("a.yaml", "a: !tag 'x # y' # c\n", [1]),
        ("a.yaml", "# yamllint disable\na: 1\n", [1]),
        ("a.yaml", "a: 'first\n  # still' # c\n", [2]),
        ("a.yaml", "a: 1\r\n# c\r\n", [2]),
        ("a.sql", "SELECT 1; -- why\n", [1]),
        ("a.sql", "-- whole line\nSELECT 1;\n", [1]),
        ("a.sql", "/* block */ SELECT 1;\n", [1]),
        ("a.sql", "/* a /* nested */ b */ SELECT 1; -- c\n", [1]),
        ("a.sql", "-- noqa: PRS\n", [1]),
        ("a.sql", "SELECT 'it''s' -- c\n", [1]),
        ("a.sql", "SELECT E'it\\'s' -- c\n", [1]),
        ("a.sql", 'SELECT "a--b" -- c\n', [1]),
        ("a.sql", "DO $$\nBEGIN\n  -- c\nEND\n$$;\n", [3]),
        ("a.sql", "DO $body$\n/* c */\n$body$;\n", [2]),
        ("a.sql", "SELECT 1--1\n", [1]),
        ("a.tf", "# whole line\n", [1]),
        ("a.tf", "// whole line\n", [1]),
        ("a.tf", "/*\nblock\n*/\nx = 1 # c\n", [1, 4]),
        ("a.tf", "x = 1 // why\n", [1]),
        ("a.tf", 'x = "${upper("}")}" # c\n', [1]),
        ("a.tf", "x = <<-EOT\n  it's\n  # c\n  EOT\ny = 1 # d\n", [3, 5]),
        ("a.tf", 'x = "${a /* c */}"\n', [1]),
        ("a.tfvars", "x = 1 # c\n", [1]),
        ("a.hcl", "x = 1 # c\n", [1]),
        ("Dockerfile", "# syntax=docker/dockerfile:1\nFROM a\n", [1]),
        ("Dockerfile", "FROM a\n# why\nRUN true\n", [2]),
        ("Dockerfile", "RUN a \\\n  # why\n  && b # c\n", [2, 3]),
        ("Dockerfile", "RUN true # why\n", [1]),
        ("Dockerfile", "RUN <<EOF\ntrue # c\n# d\nEOF\nRUN true # e\n", [2, 3, 5]),
        ("Dockerfile", "COPY <<EOF /a\nit's\n# c\nEOF\nRUN true # d\n", [3, 5]),
        ("api.Dockerfile", "RUN true # why\n", [1]),
        ("Dockerfile.dev", "RUN true # why\n", [1]),
        ("Caddyfile", "# why\n:80 {\n}\n", [1]),
        ("Caddyfile", "site {\n\tencode gzip # why\n}\n", [2]),
        ("Caddyfile", "respond deck's # note\n", [1]),
        ("Caddyfile", "respond `a\nit's` 200 # c\n", [2]),
        ("Caddyfile", "respond <<END\n  it's\n  # c\n  END 200 # d\n", [3, 4]),
        ("media.CADDYFILE", "# why\n", [1]),
        ("justfile", "# why\ncheck:\n    true\n", [1]),
        ("justfile", "check: # why\n    true\n", [1]),
        ("justfile", "x := 'a'# why\n", [1]),
        ("justfile", "check:\n    echo hi # why\n", [2]),
        ("justfile", "check:\n    # why\n    true\n", [2]),
        ("justfile", "check:\n    @# why\n", [2]),
        ("justfile", "check:\n    true;# why\n", [2]),
        ("justfile", "check:\n    #!/usr/bin/env bash\n    true;# why\n", [3]),
        ("justfile", "check:\n    #!/usr/bin/env python3\n    x = 1  # why\n", [3]),
        ("justfile", "check:\n    true\n    #!/bin/sh\n", [3]),
        ("justfile", "[script('python3')]\ncheck:\n    x = 1  # why\n", [3]),
        ("justfile", "x := `true # why`\n", [1]),
        ("justfile", "x := (\n  'a' + # why\n  'b'\n)\n", [2]),
        ("justfile", "check:\n    a {{ '}}' }} \\\n      b # why\nlint:\n    true # c\n", [3, 5]),
        ("a.just", "check:\n    true # why\n", [2]),
        (".env", "A=b # why\n", [1]),
        (".env.example", "# why\nA=b\n", [1]),
        ("local.env", "A=it's # note\n", [1]),
        ("a.toml", "# heading\n", [1]),
        ("a.toml", 'key = "v"  # why\n', [1]),
        ("a.toml", 'key = """\n# not\n""" # why\n', [3]),
        ("a.ini", "; heading\n[a]\nb = c # why\n", [1, 3]),
        (".sqlfluff", "# heading\n", [1]),
        (".editorconfig", "; heading\n", [1]),
        (".gitignore", "# heading\n", [1]),
        (".gitattributes", "# heading\n", [1]),
        ("CODEOWNERS", "# heading\n", [1]),
        (".npmrc", "# heading\n", [1]),
        ("a.conf", "a = 'x' # why\n", [1]),
        ("a.conf", "a = on# why\n", [1]),
        ("script.py.mako", "## mako comment\n", [1]),
        ("script.py.mako", "<%doc>\nhidden\n</%doc>\n", [1]),
        ("script.py.mako", "x = 1  # why\n", [1]),
        ("a.css", "a { color: red } /* why */\n", [1]),
        ("a.json", '{"a": 1} // why\n', [1]),
        ("a.json", '{/* why */"a": "//"}\n', [1]),
        ("a.html", "<p>\n<!-- why -->\n", [2]),
        ("a.svg", "<svg><!-- why --></svg>\n", [1]),
        ("a.alloy", "// why\nlogging {}\n", [1]),
        ("a.alloy", 'logging {\n\tlevel = "info" // why\n}\n', [2]),
        ("a.alloy", '/*\nlevel = "info"\n*/\n', [1]),
        ("a.SH", "true # why\n", [1]),
        ("run", "#!/bin/sh\ntrue # why\n", [2]),
        ("tool", "#!/usr/bin/env python3\nx = 1  # why\n", [2]),
        (".env", "\ufeff# why\n", [1]),
        ("run", "#!/bin/bash -e\ntrue # why\n", [2]),
        ("run", "#!/usr/bin/env -S bash -e\ntrue # why\n", [2]),
        ("requirements.txt", "# why\na==1 # why\n", [1, 2]),
        ("requirements-dev.txt", "a==1 # why\n", [1]),
        ("a.yaml", 'a: b\n  "c # d"\n', [2]),
        ("a.yaml", 'a:\n  b\n  "c # d"\n', [3]),
        ("a.yaml", 'a: b\n\n  "c # d"\n', [3]),
        ("a.yaml", '- a\n  "c # d"\n', [2]),
        ("a.yaml", '- k: a\n    "c # d"\n', [2]),
        ("a.yaml", '- - a\n   "c # d"\n', [2]),
        ("a.yaml", 'a: [b\n  "c # d"\n]\n', [2]),
    ],
)
def test_wp007_comments_fail(name: str, text: str, expected: list[int]) -> None:
    assert lines(name, text) == expected


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("a.yaml", "a: \"x # y\"\nb: 'it''s # fine'\nc: a#b\nd: [\"x # y\", 'z # w']\n"),
        ("a.yaml", "a: {b: 'c # d', \"e\":'f # g'}\n"),
        ("a.yaml", "a: 'first\n  # still the string'\n"),
        ("a.yaml", "- 'x # y'\n- - \"x # y\"\n? 'x # y'\n: 1\n"),
        ("a.yaml", "a: &anchor 'x # y'\nb: !!str 'x # y'\n"),
        ("a.yaml", "a: |\n  price # 1\n\n  more\nb: 1\n"),
        ("a.yaml", "- run: |\n    #!/bin/sh\n    echo '# x'\n"),
        ("a.yaml", "url: http://x/#y\ncron: '*/5 * * * *'\n"),
        ("a.yaml", 'a: b\n"c": "d # e"\n'),
        ("a.yaml", 'a:\n  b: c\n  "d": "e # f"\n'),
        ("a.yaml", '- a\n- "c # d"\n'),
        ("a.yaml", '- k: a\n  "c": "d # e"\n'),
        ("a.yaml", '- - a\n  - "c # d"\n'),
        ("a.yaml", '---\n"a # b": c\n---\n- "d # e"\n'),
        ("a.yaml", 'a: [b,\n  "c # d"\n]\ne:\n  - "f # g"\n'),
        ("a.yaml", 'a: http://x\nb:\n  - "f # g"\n'),
        ("requirements.txt", "a @ https://x/y.zip#sha256=0 --hash=sha256:0\n"),
        ("a.sql", "SELECT '-- x', '/* y */', \"a--b\", a->>'b', a - -b;\n"),
        ("a.sql", "SELECT $$it's data$$, $1, a$b$c;\n"),
        ("a.sql", "SELECT 'first\n-- still the string';\n"),
        ("a.tf", 'x = "http://x/#y /* z */ ${upper("# a")} $${"\n'),
        ("a.tf", "x = <<EOT\nhttp://x # y\nEOT\n"),
        ("Dockerfile", 'FROM a\nRUN echo a#b "# c" \\\n\n && true\nCMD ["# d"]\n'),
        ("Dockerfile", "RUN echo $((1<<2))\nRUN true\n"),
        ("Dockerfile", "COPY <<-EOF /a\n\t#!/bin/sh\n\tx\n\tEOF\n"),
        ("Caddyfile", 'header X "a # b"\nrespond `{"a":"# b"}` 200\nredir /a#b\n'),
        ("Caddyfile", 'header X "a \\" # b"\n'),
        ("justfile", 'set shell := ["bash", "-c"]\nx := "# a"\ny := \'# b\'\n'),
        ("justfile", "x := '''\n# a\n'''\ny := `echo '# b'`\n"),
        ("justfile", "check a='# x':\n    echo \"# {{ a }}\" '#' {{ '# y' }}\n"),
        ("justfile", "check:\n    #!/usr/bin/env bash\n    echo '\n    # x'\n"),
        ("justfile", "[doc('a: b # c')]\ncheck:\n    true\nalias c := check\n"),
        ("justfile", "check:\n    echo {{{{ x }}\n"),
        (".env", "A=\"x # y\"\nB='x # y'\nC=a#b\n"),
        ("a.toml", "a = \"# b\"\nc = '# d'\ne = '''\n# f'''\n"),
        ("a.ini", "file_template = %%(year)d_%%(rev)s\nurl = a#b\n"),
        ("a.conf", "a = '# b'\nc = 'it''s # d'\n"),
        ("script.py.mako", "revision = ${repr(up_revision)}\n"),
        ("a.css", 'a { content: "/* x */" }\n'),
        ("a.json", '{"$schema": "https://x/*y*/", "a": "\\" // b"}\n'),
        ("a.alloy", 'url = "http://x"\npath = "/a/*/*.log"\nraw = `http://x/*y*/`\n'),
        ("README.md", "# Title\n"),
        ("LICENSE", "# text\n"),
        ("notes.txt", "# text\n"),
        ("uv.lock", "# generated\n"),
        ("pnpm-lock.yaml", "# generated\n"),
        (".terraform.lock.hcl", "# generated\n"),
        (".python-version", "3.13\n"),
    ],
)
def test_wp007_files_without_comments_pass(name: str, text: str) -> None:
    assert lines(name, text) == []


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("a.yaml", 'a: "open\n'),
        ("a.sql", "SELECT 'open\n"),
        ("a.tf", 'x = "open\n'),
        ("a.tf", "x = <<EOT\nbody\n"),
        ("Caddyfile", "respond `open\n"),
        ("Caddyfile", "respond <<END\nbody\n"),
        ("justfile", "x := 'open\n"),
        ("Dockerfile", "RUN echo 'open\n"),
    ],
)
def test_wp007_quotes_the_checker_cannot_follow_fail(name: str, text: str) -> None:
    assert any("unterminated" in reason for reason in reasons(name, text))


def test_wp007_file_types_without_a_rule_fail() -> None:
    assert reasons("notes.rst", "text\n") == ["no comment rule for this file type"]


def test_wp007_text_that_is_not_utf8_fails() -> None:
    assert [item.reason for item in scan_file(Path("a.yaml"), b"\xff\xfe")] == ["not UTF-8 text"]


def test_wp007_binary_files_are_skipped() -> None:
    assert scan_file(Path("a.png"), b"\x89PNG\xff") == []


@pytest.mark.parametrize("suffix", ["ts", "tsx", "js", "jsx", "mjs", "cjs", "mts", "cts"])
def test_wp007_javascript_passes_only_when_eslint_checks_it(suffix: str) -> None:
    path = Path(f"a.{suffix}")
    assert scan_file(path, b"const a = 1;\n") != []
    assert scan_file(path, b"const a = 1;\n", javascript_by_eslint=True) == []


@pytest.mark.parametrize(
    ("suffix", "text"),
    [
        ("sql", "SELECT 1; -- a\n"),
        ("css", "a { b: c } /* a */\n"),
        ("tf", "a = 1 // a\n"),
        ("dockerignore", "a\n# a\n"),
        ("web", "FROM a\n# a\n"),
    ],
)
def test_wp007_a_known_type_named_dockerfile_is_read_as_that_type(suffix: str, text: str) -> None:
    assert len(scan_file(Path(f"Dockerfile.{suffix}"), text.encode())) == 1
    assert scan_file(Path("dockerfile.md"), b"# a\n") == []


def test_wp007_a_python_module_named_dockerfile_is_read_as_python() -> None:
    assert len(scan_file(Path("images/dockerfile.py"), b"a = 1  # b\n")) == 1
    assert scan_file(Path("images/dockerfile.py"), b'A = "$("\n') == []

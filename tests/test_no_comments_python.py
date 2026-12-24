import pytest

from no_comments.python_source import scan


@pytest.mark.parametrize(
    "text",
    [
        "x = 1  # explain\n",
        "# heading\nx = 1\n",
        "# x = 2\n",
        "# TODO: later\n",
        "# -*- coding: utf-8 -*-\n",
        "x = 1\n#!/usr/bin/env python\n",
        "def f():\n    '''Doc.'''\n",
        'class C:\n    """Doc."""\n',
        'async def f():\n    """Doc."""\n',
        '"""Module doc."""\n',
        'x = 1\n"""stray string"""\n',
        'f"stray {1}"\n',
        "x = 1  # noqa\n",
        "x = 1  # type: ignore\n",
        "x = 1  # noqa: E501 because long\n",
        "x = 1  # noqa: E501  # because long\n",
        "x = 1  # fmt: skip\n",
        "x = 1  # pragma: no cover\n",
        'x = f"{\n    1  # c\n}"\n',
        "x = (1,\n     # c\n     2)\n",
    ],
)
def test_wp007_python_comments_fail(text: str) -> None:
    assert scan(text)


@pytest.mark.parametrize(
    "text",
    [
        "#!/usr/bin/env python\nx = 1\n",
        "x = 1  # noqa: S104\n",
        "x = 1  # noqa: S104, E501\n",
        "x = f()  # type: ignore[no-untyped-call]\n",
        "x = f()  # type: ignore[arg-type, call-arg]\n",
        "x = f()  # type: ignore[assignment]  # noqa: F841\n",
        "x = f()  # noqa: F841 # type: ignore[assignment]\n",
        "x = '# not a comment'\n",
        'x = """\n# not a comment\n"""\n',
        "",
    ],
)
def test_wp007_python_pragmas_shebang_and_strings_pass(text: str) -> None:
    assert scan(text) == []


def test_wp007_python_that_does_not_parse_fails() -> None:
    assert scan("def f(:\n")
    assert scan("x = (\n")

import pytest

from no_comments.shell import scan


def lines(text: str) -> list[int]:
    found = scan(text)
    assert {item.reason for item in found} <= {"comment"}
    return [item.line for item in found]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# whole line\n", [1]),
        ("  # indented\n", [1]),
        ("echo hi # trailing\n", [1]),
        ("#x=1\n", [1]),
        ("# TODO: later\n", [1]),
        ("echo hi;# after semicolon\n", [1]),
        ("true|# after pipe\n", [1]),
        ("true&# after ampersand\n", [1]),
        ("(# in subshell\ntrue)\n", [1]),
        ("echo >#after redirect\n", [1]),
        ("set -eu\n#!/bin/sh\n", [2]),
        ("# shellcheck disable=SC2034\nx=1\n", [1]),
        ("a=(\n  one # item\n  # two\n)\n", [2, 3]),
        ("f() { # why\n  true\n}\n", [1]),
        ("case x in\n  a) # why\n    ;;\nesac\n", [2]),
        ("echo a \\\n  # after continuation\n", [2]),
        ("printf $'it\\'s' # c\n", [1]),
        ('echo $"it\'s" # c\n', [1]),
        ("echo a\\\\ # c\n", [1]),
        ("(( x << 2 )) # c\n", [1]),
        ("[[ $x == @(#a|b) ]] # c\n", [1]),
        ("[[ $l =~ (a|b)#x ]] # c\n", [1]),
        ("[[ $l =~ (a|b) # c\n]]\n", [1]),
        ("[[ a == a && # c\n b == b ]]\n", [1]),
        ("[[ (a == a) # c\n]]\n", [1]),
        ("[[ -n a ]] && (# c\ntrue)\n", [1]),
        ("echo \"${x:-it's}\" '# not' # c\n", [1]),
    ],
)
def test_wp007_shell_comments_fail(text: str, expected: list[int]) -> None:
    assert lines(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "#!/usr/bin/env bash\nset -eu\n",
        'echo "${#items[@]}" "$#" \'# not\' ${#a} $# $((16#ff))\n',
        "echo a#b http://x/#y\n",
        "echo \\# \\#a\n",
        'echo "first\n# still the string\nlast"\n',
        "echo '\n# still the string\n'\n",
        "printf $'a\\'# b'\n",
        "echo \"${x#'# y'}\"\n",
        "echo ${x/ # / }\n",
        'echo "$(printf \'%s\' "# x")"\n',
        "echo `printf '# x'`\n",
        "echo foo\\\n#bar\n",
        "echo $(case a in a) echo b;; esac)#c\n",
        "[[ $x == @(#a|b) ]]\n",
        "[[ $l =~ (a|b)#x ]]\n",
        "[[ $l == !(b #c) ]]\n",
        "[[ $l =~ ( #x) ]]\n",
        "[[ ( $l =~ (a|b)#x ) ]]\n",
        "if [[ -n $l && $l =~ (a #x) ]]; then true; fi\n",
        "",
    ],
)
def test_wp007_shell_hashes_that_are_not_comments_pass(text: str) -> None:
    assert lines(text) == []


def test_wp005_escaped_blank_before_a_hash_is_not_a_comment() -> None:
    assert lines("echo \\ # c\n") == []
    assert lines("echo \\  # c\n") == [1]


@pytest.mark.parametrize(
    "arithmetic",
    ["x=$((1<<2))", "x=$(( 1 << n ))", "x=$(( (1<<n) + 1 ))", "((x = 1 << n))", 'x="$((1<<n))"'],
)
def test_wp005_shift_inside_arithmetic_does_not_open_a_heredoc(arithmetic: str) -> None:
    assert lines(f"{arithmetic}\necho hi # c\n") == [2]


@pytest.mark.parametrize(
    ("opener", "closer"),
    [
        ("<<EOF", "EOF"),
        ("<<'EOF'", "EOF"),
        ('<< "EOF"', "EOF"),
        ("<<\\EOF", "EOF"),
        ("<<END-OF-FILE", "END-OF-FILE"),
        ("<<E'O'F", "EOF"),
        ("<<'A B'", "A B"),
        ("<<-EOF", "\tEOF"),
        ("<<--EOF", "\t-EOF"),
    ],
)
def test_wp005_heredocs_end_at_their_delimiter(opener: str, closer: str) -> None:
    assert lines(f"cat {opener}\nit's data\n{closer}\necho hi # c\n") == [4]


def test_wp007_heredoc_bodies_are_data_except_whole_line_comments() -> None:
    assert lines(": <<'NOTE'\n# explain\nNOTE\n") == [2]
    assert lines("cat <<EOF\nprice # 1\nEOF\n") == []
    assert lines("cat >run <<'EOF'\n#!/bin/sh\nexit 0\nEOF\n") == []
    assert lines("cat <<EOF\n$(true # c\n)\nEOF\n") == [2]
    assert lines("cat <<'EOF'\n$(true # c\n)\nEOF\n") == []
    assert lines("cat <<A <<B\nit's\nA\nit's\nB\ntrue # c\n") == [6]


def test_wp007_here_string_is_not_a_heredoc() -> None:
    assert lines('grep -q x <<<"$a"\nit=1 # c\n') == [2]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x=`true # c`\n", [1]),
        ("x=`\n# c\ntrue`\n", [2]),
        ('x="`true # c`"\n', [1]),
        ("x=`echo \\`true # c\\``\n", [1]),
        ("x=`true` # c\n", [1]),
        ("cat <<EOF\n`true # c`\nEOF\n", [2]),
    ],
)
def test_wp005_comments_inside_backticks_fail(text: str, expected: list[int]) -> None:
    assert lines(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x=$(true # c\n)\n", [1]),
        ('x="$(\n  # c\n  true\n)"\n', [2]),
        ('x="$(echo "$(true # c\n)")" # d\n', [1, 2]),
        ("x=$((echo a); # c\necho b)\n", [1]),
        ("x=$(case a in a) true;; esac) # c\n", [1]),
        ("x=$(case a in (a) true;; esac; # c\n)\n", [1]),
        ("x=${y:-$(true # c\n)}\n", [1]),
    ],
)
def test_wp007_comments_inside_substitutions_fail(text: str, expected: list[int]) -> None:
    assert lines(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "echo 'open\n",
        'echo "open\n',
        "x=$(true\n",
        "x=`true\n",
        "x=${y\n",
        "x=$'open\n",
        "cat <<EOF\nbody\n",
        "[[ a == @(b ]]\n",
    ],
)
def test_wp007_shell_the_checker_cannot_follow_fails(text: str) -> None:
    assert any("unterminated" in item.reason for item in scan(text))

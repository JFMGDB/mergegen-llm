import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from report import cause, kind, toks, verdict  # noqa: E402


def test_tokens_ignore_format_and_comments():
    assert toks("int a=f( x );// note") == toks("int a = f(x); /* other */")
    assert toks('s = "a // b";') == ["s", "=", '"a // b"', ";"]


def test_line_comments_kept_as_code_for_mergegen():
    # MergeGen output has no line breaks, so // cannot be dropped
    assert "/" in toks("a; // b", line_comments=False)


def test_verdicts():
    assert verdict("int a;", "int  a;") == "exact"
    assert verdict("int a ;\n// x", "int a;") == "equivalent"
    assert verdict("import b;\nimport a;", "import a;\nimport b;") == "reordered"
    assert verdict("int b;", "int a;") == "divergent"
    assert verdict("<<<<<<< ours\nint a;", "int a;") == "unresolved"


def test_kinds():
    sides = {"A": "import a;\n", "B": "import b;\n", "base": ""}
    assert kind("import a;\n", sides, "") == "kept A"
    assert kind("", sides, "") == "kept base"  # empty base: accepted both deletions
    assert kind("import a;\nimport b;\n", sides, "") == "combination"
    assert kind("import c;\n", sides, "") == "new code"


def test_causes():
    assert cause("divergent", "kept B", "kept A", None, True, False) == "other_side"
    assert cause("divergent", "combination", "kept A", None, True, False) == "combination_not_side"
    assert cause("divergent", "other", "kept A", False, True, False) == "limits"
    assert cause("divergent", "other", "combination", True, False, False) == "context_changed"
    assert cause("divergent", "other", "combination", True, True, True) == "new_tokens"

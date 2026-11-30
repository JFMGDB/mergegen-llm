import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from reproduce_check import answers, main, public_rows, public_sections, report, tables  # noqa: E402

SUMMARY = """# Summary

| Dataset | Conflicts | MergeGen |
|---|---|---|
| MergeBERT (MergeGen trained on it) | 400 | 47.5% |
| Java, last 2 months | 509 | 38.9% |
| Private JS/TS | 337 | 30.0% |
"""


def write(tmp, name, text):
    path = tmp / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_tables_compare_only_the_public_rows(tmp_path):
    want = write(tmp_path, "want.md", SUMMARY)
    other_private = write(tmp_path, "got.md", SUMMARY.replace("30.0%", "99.9%"))
    assert len(public_rows(want)) == 2
    assert tables(other_private, want) is None
    changed = write(tmp_path, "bad.md", SUMMARY.replace("38.9%", "39.0%"))
    assert "differ" in tables(changed, want)


def test_report_compares_the_public_sections(tmp_path):
    text = "# Report\n\n## MergeBERT (x)\n\n| a |\n\n## Java, last 2 months\n\n| b |\n\n## Private JS/TS\n\n| c |\n"
    want = write(tmp_path, "want.md", text)
    assert list(public_sections(want)) == ["## MergeBERT (x)\n", "## Java, last 2 months\n"]
    assert report(write(tmp_path, "same.md", text.replace("| c |", "| z |")), want) is None
    assert "Java" in report(write(tmp_path, "bad.md", text.replace("| b |", "| z |")), want)


def test_answers_last_line_wins_and_fields(tmp_path):
    rows = lambda *rs: "\n".join(json.dumps(r) for r in rs) + "\n"  # noqa: E731
    published = write(tmp_path, "pub.jsonl", rows({"index": 0, "output": "x", "time_s": 1},
                                                  {"index": 1, "output": "", "error": "boom"},
                                                  {"index": 1, "output": "y", "time_s": 2}))
    same = write(tmp_path, "new.jsonl", rows({"index": 0, "output": "x", "time_s": 9},
                                             {"index": 1, "output": "y", "time_s": 9}))
    assert answers(same, published, ["output"]) is None          # time is not compared
    other = write(tmp_path, "other.jsonl", rows({"index": 1, "output": "z"}))
    assert "1 of 1" in answers(other, published, ["output"])


def test_main_exit_status(tmp_path, capsys):
    want = write(tmp_path, "want.md", SUMMARY)
    assert main(["tables", want, want]) == 0
    assert main(["tables", write(tmp_path, "bad.md", SUMMARY.replace("400", "401")), want]) == 1
    assert "FAILED" in capsys.readouterr().err


def test_published_samples_are_consistent():
    """The repositories of the Java sample exist in its header, and the versioned answers cover it."""
    sample = json.loads((ROOT / "data/samples/java-2m.json").read_text())
    names = {c["id"].split("@", 1)[0] for c in sample["conflicts"]}
    assert names <= set(sample["repositories"])
    for ds, n in (("mergebert", 400), ("java-2m", len(sample["conflicts"]))):
        mergegen = (ROOT / f"results/answers/{ds}/mergegen.jsonl").read_text().splitlines()
        assert {json.loads(line)["index"] for line in mergegen} == set(range(n))


def test_tables_no_time_skips_the_cost_table(tmp_path):
    want = write(tmp_path, "want.md", SUMMARY + "\n## Cost and time per run\n\n| Java, last 2 months | 1.94 |\n")
    got = write(tmp_path, "got.md", SUMMARY + "\n## Cost and time per run\n\n| Java, last 2 months | 3.04 |\n")
    assert "differ" in tables(got, want)
    assert tables(got, want, no_time=True) is None
    assert main(["tables", got, want, "--no-time"]) == 0


def test_merges_lists_the_full_shas_of_one_repository(capsys):
    sample = ROOT / "data/samples/java-2m.json"
    assert main(["merges", str(sample), "rumble"]) == 0
    shas = capsys.readouterr().out.split()
    conflicts = json.loads(sample.read_text())["conflicts"]
    assert shas == sorted({c["merge"] for c in conflicts if c["id"].startswith("rumble@")})
    assert all(len(s) == 40 for s in shas)

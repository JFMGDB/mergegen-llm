"""Checks used by reproduce.sh to compare a reproduction with the published results.

  sample-mergebert RUN SAMPLE   the conflicts of RUN are exactly those of SAMPLE
                                (data/samples/mergebert-java-400.json), in the same order
  tables GOT WANT [--no-time]   the public rows (MergeBERT, Java last 2 months) of the Markdown
                                tables GOT equal those of WANT (results/summary.md); --no-time
                                skips the cost and time table (MergeGen time depends on the CPU)
  report GOT WANT               the public sections (## MergeBERT..., ## Java, last 2 months) of
                                the report GOT equal those of WANT (results/report.md)
  answers NEW PUBLISHED FIELD.. for every conflict in NEW, the given fields equal those in
                                PUBLISHED (two .jsonl files; for a repeated index the last line wins)
  repos SAMPLE                  print the repositories the conflicts of SAMPLE come from, as
                                "<name> <url>" lines (data/samples/java-2m.json)
  merges SAMPLE NAME            print the merge commits of the conflicts of SAMPLE in repository
                                NAME, one full SHA per line

Exit status 0 when the check passes, 1 when it fails.
"""
import json
import sys
from pathlib import Path

PUBLIC_ROWS = ("| MergeBERT", "| Java, last 2 months")


def sample_mergebert(run, sample):
    got = [tuple(x[1:]) for x in json.loads((Path(run) / "RAW_DATA/raw_data_ids.json").read_text())]
    want = [(c["id"], c["region"]) for c in json.loads(Path(sample).read_text())["conflicts"]]
    if got != want:
        return f"the conflicts of {run} differ from {sample}"
    print(f"OK: the {len(got)} MergeBERT conflicts are those of {sample}")
    return None


def public_rows(path, no_time=False):
    text = Path(path).read_text(encoding="utf-8")
    if no_time:
        text = text.split("## Cost and time")[0]
    return [line for line in text.splitlines(keepends=True) if line.startswith(PUBLIC_ROWS)]


def tables(got_path, want_path, no_time=False):
    got, want = public_rows(got_path, no_time), public_rows(want_path, no_time)
    if got != want:
        diff = "".join(f"- {w}+ {g}" for w, g in zip(want, got) if w != g)
        if len(got) != len(want):
            diff += f"({len(got)} rows regenerated, {len(want)} published)\n"
        return f"the regenerated tables differ from {want_path}:\n{diff}"
    print(f"OK: the {len(got)} public rows of {want_path} were reproduced ({got_path})")
    return None


def public_sections(path):
    """{heading: text} of the '## ' sections of a Markdown file whose heading is a public dataset."""
    sections, current = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines(keepends=True):
        if line.startswith("## "):
            current = line if line[3:].startswith(tuple(r[2:] for r in PUBLIC_ROWS)) else None
            if current:
                sections[current] = ""
        elif current:
            sections[current] += line
    return {h: t.strip() for h, t in sections.items()}


def report(got_path, want_path):
    got, want = public_sections(got_path), public_sections(want_path)
    if not want:
        return f"{want_path} has no public section"
    differ = [h.strip() for h in want if got.get(h) != want[h]]
    if differ:
        return f"these sections of {got_path} differ from {want_path}: {', '.join(differ)}"
    print(f"OK: the {len(want)} public sections of {want_path} were reproduced ({got_path})")
    return None


def last_by_index(path):
    rows = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["index"]] = r
    return rows


def answers(new_path, published_path, fields):
    new, published = last_by_index(new_path), last_by_index(published_path)
    differ = [i for i in sorted(new)
              if i not in published or any(new[i].get(f) != published[i].get(f) for f in fields)]
    if differ:
        return (f"{len(differ)} of {len(new)} conflicts differ from {published_path} in "
                f"{', '.join(fields)}; first indexes: {differ[:10]}")
    print(f"OK: {len(new)} of {len(new)} conflicts have the same {', '.join(fields)} as {published_path}")
    return None


def repos(sample):
    data = json.loads(Path(sample).read_text())
    used = sorted({c["id"].split("@", 1)[0] for c in data["conflicts"]})
    for name in used:
        print(name, data["repositories"][name])
    return None


def merges(sample, name):
    data = json.loads(Path(sample).read_text())
    for sha in sorted({c["merge"] for c in data["conflicts"] if c["id"].split("@", 1)[0] == name}):
        print(sha)
    return None


def main(argv):
    commands = {"sample-mergebert": (sample_mergebert, 2), "tables": (tables, 2), "report": (report, 2),
                "repos": (repos, 1), "merges": (merges, 2)}
    if argv[:1] == ["tables"] and argv[3:] == ["--no-time"]:
        error = tables(argv[1], argv[2], no_time=True)
    elif argv and argv[0] == "answers" and len(argv) >= 4:
        error = answers(argv[1], argv[2], argv[3:])
    elif argv and argv[0] in commands and len(argv) == commands[argv[0]][1] + 1:
        error = commands[argv[0]][0](*argv[1:])
    else:
        sys.exit(__doc__)
    if error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

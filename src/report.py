"""Token-level analysis of where Claude and MergeGen differ from the developer resolution.

Adapted to this project from the merge conflict report procedure shared in the course: the
tools are MergeGen and Claude (no S3M), and a conflict is a region with up to 2 context lines,
not a whole file. For each conflict answered by every tool:

- Verdict of each answer against the developer resolution, ignoring aesthetics: the texts are
  reduced to code tokens (comments, whitespace and line breaks dropped) and compared.
    exact       same text after collapsing whitespace (the metric of the MergeGen paper)
    equivalent  same token sequence (only formatting or comments differ)
    reordered   same tokens in another order (e.g. imports or members swapped); may or may not
                change behaviour, so it is reported apart and not counted as right
    divergent   different code
    unresolved  the answer still has conflict markers
  MergeGen outputs a token stream without line breaks, so where a // comment ends is unknown:
  comparisons with MergeGen drop only /* */ comments, as in compare.py.
- Kind of developer resolution: kept A, kept B, kept base (an empty side counts as kept: the
  developer accepted that side's deletion), empty, combination (every line comes
  from A, B, base or the context) or new code (some line is in none of them). New code is the
  analogue of a manual edit in the merge commit: no tool can be expected to reproduce it.
- Probable cause of each divergence, from a fixed catalogue. Causes for MergeGen come from its
  paper; causes for Claude are hypotheses (there is no paper to cite) and are marked as such.

Claude models are run several times (<model>-r<k>, see summary.py): numbers are the mean over the
runs. With more than one dataset, a last section joins them (the numbers of the final slides).
The output has only aggregate numbers, never code, so it is safe for private datasets.

Example (from the repository root; --dataset takes a name, the run folder, the MergeGen answers
and the MergeGen limits, once per dataset, as in summary.py):
  python3 src/report.py --out results/report.md \\
    --dataset "MergeBERT (MergeGen trained on it)" ../datasets/mergebert \\
        ../datasets/mergebert/OUTPUT/mergegen/results.jsonl ../datasets/mergebert/OUTPUT/mergegen/limits.jsonl \\
    --dataset "Java, last 2 months" ../datasets/java-2m \\
        ../datasets/java-2m/OUTPUT/mergegen/results.jsonl ../datasets/java-2m/OUTPUT/mergegen/limits.jsonl
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from compare import mcnemar_exact, norm
from conflict_context import split_context, with_context
from summary import runs_of

_BODY = (r'/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`'
         r'|[A-Za-z_$][A-Za-z0-9_$]*|\d[A-Za-z0-9_.]*|\S')
TOK = re.compile(r'//[^\n]*|' + _BODY, re.S)
TOK_NO_LINE_COMMENTS = re.compile(_BODY, re.S)
MARKERS = re.compile(r"^(<{7}|\|{7}|={7}|>{7})", re.M)

RIGHT = ("exact", "equivalent")
VERDICTS = ["exact", "equivalent", "reordered", "divergent", "unresolved"]
KINDS = ["kept A", "kept B", "kept base", "empty", "combination", "new code"]
SIDES = ("A", "B", "base")

# cause -> (label, explanation, source); "hypothesis" when no paper supports it
CAUSES = {
    "unresolved": ("Unresolved conflict", "The answer still has conflict markers or could not be read.",
                   "observed"),
    "limits": ("Beyond the MergeGen length limits",
               "The conflict has more than 500 input or the resolution more than 200 output tokens; "
               "MergeGen cuts the input and the output there.", "MergeGen paper, threats to validity"),
    "dev_new_code": ("Developer wrote new code",
                     "The developer resolution has lines that are in no side nor in the context, like a "
                     "manual edit in the merge commit; no tool can be expected to reproduce it.", "observed"),
    "other_side": ("Chose the other side",
                   "The developer kept one side and the tool kept the other. The paper: \"MergeGen will "
                   "have limited performance when there is no sufficient information to judge which "
                   "version should be selected\".", "MergeGen paper, discussion"),
    "side_not_combination": ("Kept one side, the developer combined both",
                             "The paper's advantage of generation is producing new tokens and flexible "
                             "combinations, including interleaving A and B; here the tool kept one side.",
                             "MergeGen paper, motivation"),
    "combination_not_side": ("Combined both sides, the developer kept one",
                             "The tool merged both changes (e.g. kept every import) where the developer "
                             "chose one side.", "hypothesis"),
    "reordered": ("Same tokens, another order",
                  "Same code in another order (imports, members, statements); in Java the order of "
                  "members does not change behaviour, the order of statements may.", "observed"),
    "context_changed": ("Changed the context lines",
                        "MergeGen regenerates the context lines around the region too; here they differ "
                        "from the input, so the answer is wrong even if the region could be right.", "observed"),
    "mixed_sides": ("Another mix of the sides",
                    "Only code from the sides and the context, combined differently from the developer.",
                    "observed"),
    "new_tokens": ("Generated code in no side",
                   "The answer has tokens that are in no side nor in the context (e.g. a wildcard import "
                   "or a name that does not exist in the conflict).", "observed"),
}


def tokens(s: str, line_comments: bool = True) -> list:
    """(token, start, end) for each code token of s; comments are dropped."""
    rx = TOK if line_comments else TOK_NO_LINE_COMMENTS
    return [(m.group(), m.start(), m.end()) for m in rx.finditer(s)
            if not m.group().startswith("/*") and not (line_comments and m.group().startswith("//"))]


def toks(s: str, line_comments: bool = True) -> list:
    return [t for t, _, _ in tokens(s, line_comments)]


def unresolved(s: str) -> bool:
    return bool(MARKERS.search(s)) or "<<<<<<<" in s or ">>>>>>>" in s


def verdict(out: str, ref: str, line_comments: bool = True) -> str:
    if unresolved(out):
        return "unresolved"
    if norm(out) == norm(ref):
        return "exact"
    to, tr = toks(out, line_comments), toks(ref, line_comments)
    if to == tr:
        return "equivalent"
    if sorted(to) == sorted(tr):
        return "reordered"
    return "divergent"


def regions(base: str, a: str, b: str):
    """(before, after, {side: region}) of a raw_data example."""
    before, after = split_context(base, a, b)
    nb, na = len(before.splitlines()), len(after.splitlines())
    out = {}
    for name, v in zip(SIDES, (a, b, base)):
        lines = v.splitlines(keepends=True)
        out[name] = "".join(lines[nb:len(lines) - na])
    return before, after, out


def kind(text: str, sides: dict, context: str) -> str:
    """Kind of a region-level resolution (developer or Claude)."""
    t = toks(text)
    for name in SIDES:  # sides first: an empty answer equal to an empty side keeps that side
        if t == toks(sides[name]):
            return f"kept {name}"
    if not t:
        return "empty"
    known = {" ".join(toks(line)) for v in (*sides.values(), context) for line in v.splitlines()}
    lines = [" ".join(toks(line)) for line in text.splitlines()]
    return "combination" if all(line in known for line in lines if line) else "new code"


def kind_mergegen(out: str, before: str, after: str, sides: dict) -> str:
    """Kind of a MergeGen answer (context + region, no line breaks): a side, empty or other."""
    t = toks(out, False)
    for name in SIDES:
        if t == toks(with_context(before, sides[name], after), False):
            return f"kept {name}"
    if t == toks(with_context(before, "", after), False):
        return "empty"
    return "other"


def cause(v: str, tool_kind: str, dev_kind: str, within_limits, context_ok: bool, new_tokens: bool) -> str:
    """First cause of the catalogue that fits a wrong answer (checked in this order)."""
    if v == "unresolved":
        return "unresolved"
    if within_limits is False:
        return "limits"
    if dev_kind == "new code":
        return "dev_new_code"
    if tool_kind.startswith("kept") and dev_kind.startswith("kept"):
        return "other_side"
    if tool_kind.startswith("kept") and dev_kind == "combination":
        return "side_not_combination"
    if tool_kind in ("combination", "new code") and dev_kind.startswith("kept"):
        return "combination_not_side"
    if v == "reordered":
        return "reordered"
    if not context_ok:
        return "context_changed"
    return "new_tokens" if new_tokens else "mixed_sides"


def known_tokens(sides: dict, before: str, after: str, line_comments: bool) -> set:
    return {t for v in (*sides.values(), before, after) for t in toks(v, line_comments)}


def load(run: Path, models: list, mergegen_jsonl: str, mergegen_limits: str):
    """Per-conflict data for every conflict answered by MergeGen and by every Claude run."""
    bases, a_s, b_s, refs = json.loads((run / "RAW_DATA/raw_data").read_text(encoding="utf-8"))
    ids = json.loads((run / "RAW_DATA/raw_data_ids.json").read_text(encoding="utf-8"))
    mergegen = {}
    for line in Path(mergegen_jsonl).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if not r.get("error"):
            mergegen[r["index"]] = r["output"]
    limits = {}
    if mergegen_limits:
        for line in Path(mergegen_limits).read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            limits[r["index"]] = r["within_limits"]
    claude = {}  # (model, run) -> {index: result}
    for m in models:
        for rep in runs_of(run, m):
            path = run / "OUTPUT/claude" / rep / "test/results.jsonl"
            claude[m, rep] = {r["index"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    common = set(mergegen)
    for d in claude.values():
        common &= set(d)
    cases = []
    for i in sorted(common):
        before, after, sides = regions(bases[i], a_s[i], b_s[i])
        context = before + after
        dev_kind = kind(refs[i], sides, context)
        known = known_tokens(sides, before, after, True)
        m_ref = with_context(before, refs[i], after)
        mg_v = verdict(mergegen[i], m_ref, False)
        mg_k = kind_mergegen(mergegen[i], before, after, sides)
        mg_t = toks(mergegen[i], False)
        ctx_b, ctx_a = toks(before, False), toks(after, False)
        mg_ctx_ok = mg_t[:len(ctx_b)] == ctx_b and (not ctx_a or mg_t[-len(ctx_a):] == ctx_a)
        mg_new = not set(mg_t) <= known_tokens(sides, before, after, False)
        lim = limits.get(i)
        case = {"index": i, "id": ids[i], "before": before, "after": after, "sides": sides,
                "ref": refs[i], "dev_kind": dev_kind, "within_limits": lim,
                "tools": {"MergeGen": [{"output": mergegen[i], "verdict": mg_v, "kind": mg_k,
                                        "cause": None if mg_v in RIGHT else cause(mg_v, mg_k, dev_kind, lim, mg_ctx_ok, mg_new)}]}}
        for (m, rep), d in claude.items():
            r = d[i]
            v = "unresolved" if r.get("parse_error") or r.get("stop_reason") == "refusal" else verdict(r["output"], refs[i])
            k = kind(r["output"], sides, context)
            case["tools"].setdefault(m, []).append(
                {"run": rep, "output": r["output"], "verdict": v, "kind": k,
                 "cause": None if v in RIGHT else cause(v, k, dev_kind, None, True,
                                                        not set(toks(r["output"])) <= known)})
        cases.append(case)
    return cases


def mean_counts(cases, tool, key):
    """Counter of key over the runs of a tool, divided by the number of runs."""
    runs = len(cases[0]["tools"][tool])
    c = Counter(r[key] for case in cases for r in case["tools"][tool])
    return {k: v / runs for k, v in c.items()}


def fmt(x, n):
    return f"{x:.0f} ({x / n:.1%})" if n else "-"


def markdown(name, cases, tools):
    n = len(cases)
    lines = [f"## {name}", "", f"{n} conflicts answered by every tool. Claude: mean over its runs.", "",
             "| Tool | Exact | Equivalent (format/comments) | Right (exact + equivalent) | Same tokens, other order | Divergent | Unresolved |",
             "|---|---|---|---|---|---|---|"]
    for t in tools:
        c = mean_counts(cases, t, "verdict")
        right = c.get("exact", 0) + c.get("equivalent", 0)
        lines.append(f"| {t} | {fmt(c.get('exact', 0), n)} | {fmt(c.get('equivalent', 0), n)} | **{fmt(right, n)}** | "
                     f"{fmt(c.get('reordered', 0), n)} | {fmt(c.get('divergent', 0), n)} | {fmt(c.get('unresolved', 0), n)} |")

    lines += ["", "Right (exact + equivalent) by kind of developer resolution:", "",
              "| Developer resolution | Conflicts | " + " | ".join(tools) + " |", "|---|---|" + "---|" * len(tools)]
    for k in KINDS:
        sub = [c for c in cases if c["dev_kind"] == k]
        if not sub:
            continue
        cells = []
        for t in tools:
            runs = len(sub[0]["tools"][t])
            ok = sum(r["verdict"] in RIGHT for c in sub for r in c["tools"][t]) / runs
            cells.append(f"{ok / len(sub):.1%}")
        lines.append(f"| {k} | {len(sub)} ({len(sub) / n:.0%}) | " + " | ".join(cells) + " |")

    lines += ["", "Exact match when the developer wrote new code (lines in no side nor in the context) "
              "and when not:", "",
              "| Developer resolution | Conflicts | " + " | ".join(tools) + " |", "|---|---|" + "---|" * len(tools)]
    for label, new in (("no new code", False), ("new code", True)):
        sub = [c for c in cases if (c["dev_kind"] == "new code") == new]
        if not sub:
            continue
        cells = []
        for t in tools:
            runs = len(sub[0]["tools"][t])
            ok = sum(r["verdict"] == "exact" for c in sub for r in c["tools"][t]) / runs
            cells.append(f"{ok / len(sub):.1%}")
        lines.append(f"| {label} | {len(sub)} | " + " | ".join(cells) + " |")

    lines += ["", "Probable cause of each wrong answer (MergeGen causes from its paper; Claude causes are hypotheses "
              "unless observed):", "",
              "| Cause | Source | " + " | ".join(tools) + " |", "|---|---|" + "---|" * len(tools)]
    per_tool = {t: mean_counts(cases, t, "cause") for t in tools}
    for key, (label, _, source) in CAUSES.items():
        if not any(per_tool[t].get(key) for t in tools):
            continue
        src = source if key not in ("other_side", "side_not_combination") else source + " (for Claude: hypothesis)"
        lines.append(f"| {label} | {src} | " + " | ".join(f"{per_tool[t].get(key, 0):.0f}" for t in tools) + " |")

    lines.append("| **Total wrong answers** | | " + " | ".join(
        f"**{sum(v for k, v in per_tool[t].items() if k):.0f}**" for t in tools) + " |")

    lines += ["", "Each Claude model vs MergeGen (right = exact or equivalent; Claude = right in the majority of "
              "its runs; same answer = same tokens):", "",
              "| Model | Both right | Only Claude | Only MergeGen | Neither | McNemar p | Same answer as MergeGen |",
              "|---|---|---|---|---|---|---|"]
    for t in tools[1:]:
        both = oc = om = same = 0
        for c in cases:
            runs = c["tools"][t]
            ok_c = sum(r["verdict"] in RIGHT for r in runs) * 2 > len(runs)
            ok_m = c["tools"]["MergeGen"][0]["verdict"] in RIGHT
            both += ok_c and ok_m
            oc += ok_c and not ok_m
            om += ok_m and not ok_c
            mg = toks(c["tools"]["MergeGen"][0]["output"], False)
            same += sum(toks(with_context(c["before"], r["output"], c["after"]), False) == mg for r in runs) / len(runs)
        lines.append(f"| {t} | {both} | {oc} | {om} | {n - both - oc - om} | {mcnemar_exact(oc, om):.4f} | "
                     f"{same:.0f} ({same / n:.1%}) |")
    return lines


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--dataset", nargs=4, action="append", required=True,
                   metavar=("NAME", "RUN", "MERGEGEN_JSONL", "MERGEGEN_LIMITS"),
                   help="one dataset: name in the tables, run folder, MergeGen answers and limits")
    p.add_argument("--models", nargs="+", default=["claude-opus-5-5", "claude-sonnet-5-5"])
    p.add_argument("--out", help="write the Markdown report to this file")
    args = p.parse_args()

    lines = ["# Token-level analysis", "",
             "Generated by `src/report.py`. Right = exact or equivalent (same code tokens: whitespace, "
             "line breaks and comments ignored).", ""]
    every = []
    for name, run, mergegen_jsonl, limits in args.dataset:
        cases = load(Path(run), args.models, mergegen_jsonl, limits)
        tools = ["MergeGen"] + [m for m in args.models if m in cases[0]["tools"]]
        lines += markdown(name, cases, tools) + [""]
        every += cases
    if len(args.dataset) > 1:
        lines += markdown(f"All {len(args.dataset)} datasets together", every, tools) + [""]
    text = "\n".join(lines)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()

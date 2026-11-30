"""One-command demo: Claude models x course MergeGen x dataset on the same conflicts.

Runs compare.py once per Claude model (CSV per model in --csv-dir, default results/), then prints one summary
table (all conflicts and only those within the MergeGen length limits), the pairwise
agreement, time, tokens and cost, and a few conflicts where the tools disagree.

Example (from the mergegen-llm folder):
    python3 src/demo.py --run ../datasets/java-2m --name java-2m \
        --models claude-opus-5-5-r1 claude-sonnet-5-5-r1 \
        --mergegen-jsonl ../datasets/java-2m/OUTPUT/mergegen/results.jsonl \
        --mergegen-limits ../datasets/java-2m/OUTPUT/mergegen/limits.jsonl
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

from compare import norm, wilson, mcnemar_exact

HERE = Path(__file__).resolve().parent
# USD per million tokens (input, output), Anthropic API list prices (docs cached 2026-10-06)
PRICES = {"claude-opus-5-5": (4.00, 20.00), "claude-sonnet-5-5": (2.00, 10.00)}


def price(model):
    """(input, output) price of a model or of one of its runs (<model>-r<k>)."""
    return PRICES.get(re.sub(r"-r\d+$", "", model), (float("nan"), float("nan")))
csv.field_size_limit(sys.maxsize)


def pct(k, n):
    if not n:
        return "-"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.0%} ({lo:.0%}-{hi:.0%})"


def is_true(v):
    return v == "True"


def short(text, lines=8):
    rows = text.strip("\n").splitlines() or ["(empty)"]
    cut = rows[:lines] + ([f"... (+{len(rows) - lines} lines)"] if len(rows) > lines else [])
    return "\n".join("      " + r for r in cut)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", required=True, help="run folder (RAW_DATA/, OUTPUT/)")
    p.add_argument("--name", default="demo", help="tag for the CSV names")
    p.add_argument("--models", nargs="+", default=["claude-opus-5-5", "claude-sonnet-5-5"])
    p.add_argument("--mergegen-jsonl", required=True)
    p.add_argument("--mergegen-limits")
    p.add_argument("--mergegen-label", default="MergeGen (course)", help="name of the MergeGen model in the tables")
    p.add_argument("--mergegen-setup", default="course model best_model.pt (CodeT5-small)",
                   help="description of the MergeGen model in the setup note")
    p.add_argument("--csv-dir", default="results", help="where the CSV of each model is written")
    p.add_argument("--examples", type=int, default=3, help="disagreement examples to show (one per pattern)")
    p.add_argument("--project", type=int, nargs="*", default=[400, 63199],
                   help="conflict counts to project the cost to (default: 400 and all 63,199 valid Java conflicts)")
    args = p.parse_args()

    w = max(18, *(len(m) + 2 for m in args.models), len(args.mergegen_label) + 1)  # name column width
    data = {}
    for m in args.models:
        out = Path(args.csv_dir) / f"compare-{args.name}-{m}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(HERE / "compare.py"), "--run", args.run, "--model", m,
               "--mergegen-jsonl", args.mergegen_jsonl, "--out", str(out)]
        if args.mergegen_limits:
            cmd += ["--mergegen-limits", args.mergegen_limits]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        with out.open(encoding="utf-8") as f:
            data[m] = {int(r["index"]): r for r in csv.DictReader(f)}

    # only conflicts that every tool answered
    common = sorted(set.intersection(*(set(i for i, r in d.items() if r["mergegen_eq_dataset"] != "")
                                       for d in data.values())))
    first = data[args.models[0]]
    inside = [i for i in common if is_true(first[i]["within_mergegen_limits"])]
    n = len(common)

    print(f"\n=== {n} Java conflicts, same conflicts for every tool ===")
    print("'Equal' = exact match with the developer resolution after collapsing whitespace.")
    print(f"{'tool':<{w}}{'equal to dataset (all)':<30}{'within MergeGen limits':<30}"
          f"{'mean time':<12}{'tokens in/out':<{w}}{'cost (USD)'}")
    for m in args.models:
        d = data[m]
        k = sum(is_true(d[i]["claude_eq_dataset"]) for i in common)
        ki = sum(is_true(d[i]["claude_eq_dataset"]) for i in inside)
        t = sum(float(d[i]["time_s"]) for i in common) / n
        tin = sum(int(d[i]["input_tokens"]) for i in common)
        tout = sum(int(d[i]["output_tokens"]) for i in common)
        pin, pout = price(m)
        cost = tin * pin / 1e6 + tout * pout / 1e6
        print(f"{m:<{w}}{pct(k, n):<30}{pct(ki, len(inside)):<30}{t:>6.1f}s API  "
              f"{tin}/{tout:<10}{cost:.2f} ({cost / n:.4f}/conflict)")
    k = sum(is_true(first[i]["mergegen_eq_dataset"]) for i in common)
    ki = sum(is_true(first[i]["mergegen_eq_dataset"]) for i in inside)
    t = sum(float(first[i]["mergegen_time_s"]) for i in common) / n
    print(f"{args.mergegen_label:<{w}}{pct(k, n):<30}{pct(ki, len(inside)):<30}{t:>6.1f}s CPU  "
          f"{'-':<{w}}0 (local)")
    print(f"(95% Wilson CI in parentheses; {len(inside)} of {n} conflicts fit the MergeGen limits "
          "of 500 input / 200 output tokens)")

    print(f"\n=== Cost (Anthropic API list prices; Batch API = 50% off, results within 24h) ===")
    head = f"{'tool':<{w}}{'total':>10}{'per conflict':>14}{'per correct':>13}"
    head += "".join(f"{f'{k:,} conflicts':>27}" for k in args.project)
    print(head)
    for m in args.models:
        d = data[m]
        tin = sum(int(d[i]["input_tokens"]) for i in common)
        tout = sum(int(d[i]["output_tokens"]) for i in common)
        pin, pout = price(m)
        cost = tin * pin / 1e6 + tout * pout / 1e6
        ok = sum(is_true(d[i]["claude_eq_dataset"]) for i in common)
        row = f"{m:<{w}}{f'${cost:.2f}':>10}{f'${cost / n:.4f}':>14}{(f'${cost / ok:.4f}' if ok else '-'):>13}"
        row += "".join(f"{f'${cost / n * k:,.2f} (batch ${cost / n * k / 2:,.2f})':>27}" for k in args.project)
        print(row)
    t = sum(float(first[i]["mergegen_time_s"]) for i in common) / n
    row = f"{args.mergegen_label:<{w}}{'$0':>10}{'$0':>14}{'$0':>13}"
    row += "".join(f"{f'~{t * k / 3600:,.1f} h CPU':>27}" for k in args.project)
    print(row)
    print("MergeGen has no API cost, but it needs a trained model (GPU training) and local compute;"
          "\nits projection is CPU time on this machine.")

    print("\n=== Each Claude model vs MergeGen (all conflicts) ===")
    for m in args.models:
        d = data[m]
        c = {i: is_true(d[i]["claude_eq_dataset"]) for i in common}
        g = {i: is_true(d[i]["mergegen_eq_dataset"]) for i in common}
        both = sum(c[i] and g[i] for i in common)
        oc = sum(c[i] and not g[i] for i in common)
        og = sum(g[i] and not c[i] for i in common)
        same = sum(is_true(d[i]["claude_eq_mergegen"]) for i in common)
        print(f"{m:<{w}} both right {both:>3} | only Claude {oc:>3} | only MergeGen {og:>3} | "
              f"neither {n - both - oc - og:>3} | same answer {same:>3} | McNemar p = {mcnemar_exact(oc, og):.4f}")
    if len(args.models) > 1:
        a, b = args.models[:2]
        same = sum(norm(data[a][i]["resolution_claude"]) == norm(data[b][i]["resolution_claude"]) for i in common)
        print(f"{a} and {b} give the same answer in {same}/{n}")

    # who gets each conflict right: one pattern per combination of tools
    tools = args.models + ["MergeGen"]

    def right(i):
        flags = tuple(is_true(data[m][i]["claude_eq_dataset"]) for m in args.models)
        return flags + (is_true(first[i]["mergegen_eq_dataset"]),)

    patterns = {}
    for i in common:
        patterns.setdefault(right(i), []).append(i)
    print(f"\n=== Who gets each conflict right ({n} conflicts) ===")
    print("".join(f"{t:<{w}}" for t in tools) + f"{'conflicts':>10}   examples")
    for key, idx in sorted(patterns.items(), key=lambda kv: -len(kv[1])):
        cells = "".join(f"{'right' if ok else 'wrong':<{w}}" for ok in key)
        print(f"{cells}{len(idx):>10}   {', '.join(map(str, idx[:6]))}{' ...' if len(idx) > 6 else ''}")

    if args.examples:
        divergent = [(key, idx) for key, idx in sorted(patterns.items(), key=lambda kv: -len(kv[1]))
                     if any(key) and not all(key)]
        print(f"\n=== Where the tools disagree: one example per pattern (up to {args.examples}) ===")
        for key, idx in divergent[: args.examples]:
            i = idx[0]
            r = first[i]
            verdict = ", ".join(f"{t} {'right' if ok else 'wrong'}" for t, ok in zip(tools, key))
            print(f"\n--- conflict {i}: {verdict} ---")
            rows = [("A (with context)", r["scenario_a"]), ("B (with context)", r["scenario_b"]),
                    ("dataset (developer)", r["resolution_dataset"])]
            rows += [(m, data[m][i]["resolution_claude"]) for m in args.models]
            rows.append(("MergeGen (context + region)", r["resolution_mergegen"]))
            for label, text in rows:
                print(f"  {label}:")
                print(short(text))

    print("\nSetup: Claude via API with adaptive thinking, effort 'medium', same prompt for every model;"
          "\nno temperature/top_p/top_k sent (rejected by the current Claude models, per the API docs)."
          f"\nMergeGen: {args.mergegen_setup} on CPU, beam 3. Its answer has the"
          "\ncontext lines around the region, so the same context is added to the dataset resolution."
          "\nMergeGen CPU time and Claude API latency are not directly comparable.")


if __name__ == "__main__":
    main()

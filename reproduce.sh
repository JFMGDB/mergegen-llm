#!/usr/bin/env bash
# Reproduce the results on the two public datasets (the private one cannot be reproduced: its code
# is never published). Runs the same way inside the Docker image (see REPRODUCING.md) and locally.
#
# Usage: ./reproduce.sh <command> [options]
#
#   fetch       download the MergeBERT dataset (Zenodo 6366908, 0.94 GB) and clone the Java
#               repositories of data/samples/java-2m.json, into $WORK
#   tables      rebuild both public samples from their sources, put the versioned answers of
#               results/answers/ in them and regenerate the tables, with no API call and no model;
#               checks the public rows of results/summary.md and sections of results/report.md
#                 --mergebert DIR    extracted MergeBERT dataset (default: $WORK/fse2022)
#                 --java-clones DIR  full clones, one folder per repository (default: $WORK/repos)
#                 --java-mined DIR   a run folder already mined from those clones (skips mining)
#   mergegen [DIR] [--limit N]
#               run the course MergeGen model again on both samples (DIR, default $WORK/mergegen, holds
#               mergegen_inference.py, codet5-small-local/ and best_model.pt) and check that every
#               answer equals the versioned one; on the whole samples, also regenerate the tables
#   claude [--dataset java-2m|mergebert] [--model M] [--runs N] [--limit N] [--workers N]
#               new Claude runs on a public sample (needs ANTHROPIC_API_KEY, costs money: one Opus
#               run on the 509 recent Java conflicts is about US$ 4) and their summary next to
#               the published one
#   demo        the demonstration of the course (recent Java merges): one table with MergeGen, Opus
#               and Sonnet against the developer, time, tokens and cost, and conflicts where the
#               tools disagree; from the versioned answers (first run of each model)
#   test        unit tests
#
# Environment:
#   WORK             data and run folders (default: ../reproduce)
#   PYTHON           interpreter for everything but MergeGen (default: python3)
#   MERGEGEN_PYTHON  Python 3.10 with requirements-mergegen.txt, for MergeGen (default: $PYTHON)
set -euo pipefail
cd "$(dirname "$0")"

WORK=${WORK:-../reproduce}
PYTHON=${PYTHON:-python3}
MERGEGEN_PYTHON=${MERGEGEN_PYTHON:-$PYTHON}
MODELS=(claude-opus-5-5 claude-sonnet-5-5)
MERGEBERT_URL="https://zenodo.org/records/6366908/files/fse-2022-MergeBERT-data.tar.bz2?download=1"
MERGEBERT_MD5=0912518605e7155051f3c0fc1492687f

usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//' >&2; exit 2; }
step() { printf '\n== %s\n' "$*"; }
check() { "$PYTHON" src/reproduce_check.py "$@"; }
md5() {
  "$PYTHON" - "$1" <<'PY'
import hashlib, sys
h = hashlib.md5()
with open(sys.argv[1], "rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
print(h.hexdigest())
PY
}
label() {  # dataset name in the tables of results/
  case "$1" in
    mergebert) echo "MergeBERT (MergeGen trained on it)" ;;
    java-2m) echo "Java, last 2 months" ;;
    *) return 1 ;;
  esac
}

need_samples() {
  for ds in mergebert java-2m; do
    [ -f "$WORK/$ds/RAW_DATA/raw_data" ] || { echo "$WORK/$ds not found: run ./reproduce.sh tables first" >&2; exit 1; }
  done
}

summarize() {  # out, then MergeGen answers and limits of MergeBERT and of Java
  "$PYTHON" src/summary.py --models "${MODELS[@]}" --out "$1" \
    --dataset "$(label mergebert)" "$WORK/mergebert" "$2" "$3" \
    --dataset "$(label java-2m)" "$WORK/java-2m" "$4" "$5" > /dev/null
}

cmd_fetch() {
  mkdir -p "$WORK/repos"
  check repos data/samples/java-2m.json | while read -r name url; do
    if [ -d "$WORK/repos/$name" ]; then
      step "$name: already cloned"
    else
      step "$name: cloning $url"
      for try in 1 2 3; do  # large clones over slow links sometimes drop: try again from scratch
        rm -rf "$WORK/repos/$name.part"
        if git clone --no-checkout --quiet "$url" "$WORK/repos/$name.part"; then break; fi
        [ "$try" -lt 3 ] || { echo "could not clone $url: run fetch again" >&2; exit 1; }
        echo "clone failed, trying again ($((try + 1))/3)"
      done
      mv "$WORK/repos/$name.part" "$WORK/repos/$name"
    fi
    # a merge of the sample may no longer be on any branch (e.g. the branch was deleted after the
    # mining): GitHub still serves it by its SHA, and a ref keeps it visible to the mining
    missing=()
    while read -r sha; do
      git -C "$WORK/repos/$name" cat-file -e "$sha^{commit}" 2>/dev/null || missing+=("$sha")
    done < <(check merges data/samples/java-2m.json "$name")
    if [ ${#missing[@]} -gt 0 ]; then
      echo "fetching ${#missing[@]} merge commits of the sample that are on no branch any more"
      git -C "$WORK/repos/$name" fetch --quiet origin "${missing[@]}" < /dev/null
    fi
    while read -r sha; do
      git -C "$WORK/repos/$name" update-ref "refs/sample/$sha" "$sha"
    done < <(check merges data/samples/java-2m.json "$name")
  done
  if [ -d "$WORK/fse2022/automated-analysis-data/Java" ]; then
    step "MergeBERT dataset: already in $WORK/fse2022"
  else
    archive=$WORK/fse-2022-MergeBERT-data.tar.bz2
    if [ ! -f "$archive" ]; then
      step "MergeBERT dataset: downloading 0.94 GB from Zenodo (resumes if interrupted)"
      curl -fL --retry 5 --progress-bar -C - -o "$archive.part" "$MERGEBERT_URL"
      mv "$archive.part" "$archive"
    fi
    [ "$(md5 "$archive")" = "$MERGEBERT_MD5" ] || { rm "$archive"; echo "checksum mismatch: run fetch again" >&2; exit 1; }
    step "MergeBERT dataset: extracting the Java conflicts (3.7 GB, a few minutes)"
    rm -rf "$WORK/fse2022.part" && mkdir "$WORK/fse2022.part"
    tar -xjf "$archive" -C "$WORK/fse2022.part" fse2022/automated-analysis-data/Java
    mv "$WORK/fse2022.part/fse2022" "$WORK/fse2022" && rmdir "$WORK/fse2022.part"
    rm "$archive"
  fi
  step "Done: data in $WORK"
}

cmd_tables() {
  local mergebert=$WORK/fse2022 clones=$WORK/repos mined=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --mergebert) mergebert=$2; shift 2 ;;
      --java-clones) clones=$2; shift 2 ;;
      --java-mined) mined=$2; shift 2 ;;
      *) usage ;;
    esac
  done
  [ -d "$mergebert/automated-analysis-data/Java" ] || { echo "$mergebert has no MergeBERT data: run ./reproduce.sh fetch first" >&2; exit 1; }

  step "MergeBERT: first 400 Java conflicts"
  "$PYTHON" src/prepare_mergebert.py --data "$mergebert" --langs Java --limit 400 --out "$WORK/mergebert"
  check sample-mergebert "$WORK/mergebert" data/samples/mergebert-java-400.json

  step "Java, last 2 months: merge commits since 2024-01-01, then the published sample"
  if [ -z "$mined" ]; then
    mined=$WORK/java-recent
    if [ -f "$mined/RAW_DATA/raw_data" ]; then
      echo "already mined in $mined (delete it to mine again)"
    else
      repos=()
      while read -r name _; do
        [ -d "$clones/$name" ] || { echo "$clones/$name not found: run ./reproduce.sh fetch first" >&2; exit 1; }
        repos+=("$clones/$name")
      done < <(check repos data/samples/java-2m.json)
      "$PYTHON" src/mine_conflicts.py "${repos[@]}" --langs Java --since 2024-01-01 --out "$mined"
    fi
  fi
  "$PYTHON" src/sample_conflicts.py --run "$mined" --out "$WORK/java-2m" --ids data/samples/java-2m.json

  step "Versioned answers -> run folders"
  for ds in mergebert java-2m; do
    for f in results/answers/"$ds"/claude-*.jsonl; do
      run=$(basename "$f" .jsonl)
      mkdir -p "$WORK/$ds/OUTPUT/claude/$run/test"
      cp "$f" "$WORK/$ds/OUTPUT/claude/$run/test/results.jsonl"
    done
  done

  step "Tables"
  summarize "$WORK/summary-public.md" \
    results/answers/mergebert/mergegen.jsonl results/answers/mergebert/mergegen-limits.jsonl \
    results/answers/java-2m/mergegen.jsonl results/answers/java-2m/mergegen-limits.jsonl
  check tables "$WORK/summary-public.md" results/summary.md

  step "Token-level analysis"
  "$PYTHON" src/report.py --out "$WORK/report-public.md" \
    --dataset "$(label mergebert)" "$WORK/mergebert" \
        results/answers/mergebert/mergegen.jsonl results/answers/mergebert/mergegen-limits.jsonl \
    --dataset "$(label java-2m)" "$WORK/java-2m" \
        results/answers/java-2m/mergegen.jsonl results/answers/java-2m/mergegen-limits.jsonl > /dev/null
  check report "$WORK/report-public.md" results/report.md
}

cmd_mergegen() {
  local dir=$WORK/mergegen limit=() failed=0
  case "${1:-}" in ""|--limit) ;; *) dir=$1; shift ;; esac
  case "${1:-}" in --limit) limit=(--limit "$2") ;; "") ;; *) usage ;; esac
  [ -f "$dir/best_model.pt" ] || { echo "$dir/best_model.pt not found (course mergegen.zip)" >&2; exit 1; }
  need_samples
  for ds in mergebert java-2m; do
    out=$WORK/$ds/OUTPUT/mergegen-rerun
    step "$(label "$ds"): MergeGen answers (about 2 s per conflict on CPU; resumable)"
    "$MERGEGEN_PYTHON" src/run_mergegen.py --run "$WORK/$ds" --mergegen-dir "$dir" \
        ${limit[@]+"${limit[@]}"} --out "$out/results.jsonl" | grep -v '^  \['
    check answers "$out/results.jsonl" "results/answers/$ds/mergegen.jsonl" output || failed=1
    step "$(label "$ds"): MergeGen length limits"
    "$MERGEGEN_PYTHON" src/mergegen_limits.py --run "$WORK/$ds" --mergegen-dir "$dir" \
        ${limit[@]+"${limit[@]}"} --out "$out/limits.jsonl"
    check answers "$out/limits.jsonl" "results/answers/$ds/mergegen-limits.jsonl" \
        conflict_tokens reference_tokens within_limits || failed=1
  done
  if [ ${#limit[@]} -eq 0 ]; then
    step "Tables with the new MergeGen answers"
    summarize "$WORK/summary-mergegen-rerun.md" \
      "$WORK/mergebert/OUTPUT/mergegen-rerun/results.jsonl" "$WORK/mergebert/OUTPUT/mergegen-rerun/limits.jsonl" \
      "$WORK/java-2m/OUTPUT/mergegen-rerun/results.jsonl" "$WORK/java-2m/OUTPUT/mergegen-rerun/limits.jsonl"
    check tables "$WORK/summary-mergegen-rerun.md" results/summary.md --no-time || failed=1
  fi
  return $failed
}

cmd_claude() {
  local ds=java-2m model=claude-opus-5-5 runs=1 limit=() workers=4
  while [ $# -gt 0 ]; do
    case "$1" in
      --dataset) ds=$2; shift 2 ;;
      --model) model=$2; shift 2 ;;
      --runs) runs=$2; shift 2 ;;
      --limit) limit=(--limit "$2"); shift 2 ;;
      --workers) workers=$2; shift 2 ;;
      *) usage ;;
    esac
  done
  label "$ds" > /dev/null || { echo "--dataset must be mergebert or java-2m" >&2; exit 2; }
  need_samples
  local run=$WORK/claude-$ds
  mkdir -p "$run/OUTPUT/claude"
  cp -r "$WORK/$ds/RAW_DATA" "$WORK/$ds/all_index" "$run/"
  local first; first=$(( $(find "$run/OUTPUT/claude" -maxdepth 1 -name "$model-r*" | wc -l) + 1 ))
  for k in $(seq "$first" $(( first + runs - 1 ))); do
    step "$(label "$ds"): $model, run $k"
    "$PYTHON" src/run_claude.py --run "$run" --model "$model" --workers "$workers" ${limit[@]+"${limit[@]}"}
    # a run is kept only when every conflict got an answer; otherwise the same command resumes it
    "$PYTHON" - "$run" "$model" ${limit[@]+"${limit[@]:1}"} <<'PY' || exit 1
import json, sys
run, model = sys.argv[1], sys.argv[2]
test = json.load(open(f"{run}/all_index"))["test"]
want = set(test[:int(sys.argv[3])] if len(sys.argv) > 3 else test)
path = f"{run}/OUTPUT/claude/{model}/test/results.jsonl"
missing = want - {json.loads(l)["index"] for l in open(path, encoding="utf-8") if l.strip()}
if missing:
    sys.exit(f"\n{len(missing)} of {len(want)} conflicts failed (API errors above): "
             "run the same command again to retry them")
PY
    mv "$run/OUTPUT/claude/$model" "$run/OUTPUT/claude/$model-r$k"
  done
  step "Exact match of the new runs (full tables in $WORK/summary-claude-$ds.md)"
  "$PYTHON" src/summary.py --models "$model" --out "$WORK/summary-claude-$ds.md" \
    --dataset "$(label "$ds")" "$run" "results/answers/$ds/mergegen.jsonl" "results/answers/$ds/mergegen-limits.jsonl" \
    | awk '/^\| Dataset \| Conflicts/ {p = 1} p && /^$/ {exit} p'
  step "Published exact match (results/summary.md, 3 runs per model, all conflicts of the sample)"
  sed -n '/^## Exact match/,/^## Ignoring comments/p' results/summary.md \
    | grep -F -e "| Dataset | Conflicts" -e "|---|" -e "| $(label "$ds") |" | head -3
}

cmd_demo() {
  need_samples
  "$PYTHON" src/demo.py --run "$WORK/java-2m" --name java-2m --csv-dir "$WORK/demo" \
    --models claude-opus-5-5-r1 claude-sonnet-5-5-r1 \
    --mergegen-jsonl results/answers/java-2m/mergegen.jsonl \
    --mergegen-limits results/answers/java-2m/mergegen-limits.jsonl
}

cmd_test() { "$PYTHON" -m pytest -q tests; }

[ $# -ge 1 ] || usage
command=$1; shift
case "$command" in
  fetch|tables|mergegen|claude|demo|test) "cmd_$command" "$@" ;;
  -h|--help|help) usage ;;
  *) usage ;;
esac

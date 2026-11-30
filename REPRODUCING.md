# Reproducing the results

This guide reproduces every number of the two **public** datasets in [`results/`](results/), in Docker, from a fresh clone. The third dataset (private JavaScript/TypeScript repositories) cannot be reproduced: its code is never published, only its aggregate numbers.

There are four levels. Each one needs only the steps above it:

| Level | Command | What it shows | Needs | Time |
|---|---|---|---|---|
| 1 | `tables` | The tables of `results/summary.md` and `results/report.md` come from the versioned answers, on the same conflicts | Docker and internet | download + about 15 min |
| 2 | `demo` | The course demonstration: MergeGen, Opus and Sonnet on the recent Java merges, with examples | level 1 | seconds |
| 3 | `mergegen` | Running MergeGen again gives the same answers, one by one | level 1 + the course MergeGen folder | 30 to 45 min on CPU |
| 4 | `claude` | New Claude runs give accuracies close to the published ones | level 1 + an Anthropic API key (costs money) | about 10 min per run |

Times measured on a laptop (8-core x86-64 CPU); downloads depend on the speed of Zenodo and GitHub.

## Prerequisites

- **Docker** with **Docker Compose v2** (the `docker compose` command): Docker Desktop on macOS and Windows (WSL 2 backend), or Docker Engine on Linux. Check with `docker compose version`.
- **About 10 GB of free disk:** image 1.8 GB, MergeBERT Java conflicts 3.7 GB, repository clones 1.2 GB, MergeGen model 0.5 GB.
- **Internet:** about 2.1 GB of downloads (0.94 GB from Zenodo, 1.2 GB from GitHub).
- For level 3, the **course MergeGen folder** (from `mergegen.zip`, course Drive): `mergegen_inference.py`, `codet5-small-local/` and `best_model.pt`.
- For level 4, an **Anthropic API key** with credit.

Nothing is installed on the host besides Docker; everything the steps download or create goes into the `work/` folder of the repository (ignored by git).

## Step 0: clone and build

```bash
git clone https://github.com/JFMGDB/mergegen-llm
cd mergegen-llm
mkdir work                 # create it yourself, so its files belong to your user
docker compose build       # about 5 min the first time
docker compose run --rm repro help
```

`help` lists the commands. Every command below is `docker compose run --rm repro <command>`; the container runs [`reproduce.sh`](reproduce.sh), which can also be read to see exactly what each command does.

On Linux, the container writes to `work/` as user and group 1000. If `id -u` or `id -g` gives another number, tell Compose your ids once (they go to `.env`, which Compose reads):

```bash
printf 'UID=%s\nGID=%s\n' "$(id -u)" "$(id -g)" >> .env
```

## Step 1: download the data (`fetch`)

```bash
docker compose run --rm repro fetch
```

It clones the 6 Java repositories of the recent sample (`git clone --no-checkout`: full history, no working tree) into `work/repos/`. If a merge commit of the sample is no longer on any branch (in `rumble`, a branch was deleted after the mining), it fetches that commit by its SHA, which GitHub still serves. Then it downloads the MergeBERT dataset from [Zenodo 6366908](https://zenodo.org/record/6366908), checks its MD5 and extracts only its Java conflicts into `work/fse2022/`. If interrupted, run it again: finished parts are kept and the download resumes.

Expected end:

```
== MergeBERT dataset: extracting the Java conflicts (3.7 GB, a few minutes)

== Done: data in /work
```

## Step 2: regenerate the tables (`tables`)

```bash
docker compose run --rm repro tables
```

What it does, with no API call and no model:

1. **MergeBERT:** takes the first 400 valid Java conflicts in file-id order (`src/prepare_mergebert.py`) and checks they are those listed in [`data/samples/mergebert-java-400.json`](data/samples/mergebert-java-400.json).
2. **Java, last 2 months:** mines every merge commit since 2024-01-01 of the 6 clones (`src/mine_conflicts.py`, the slowest part), then keeps exactly the 509 conflicts listed in [`data/samples/java-2m.json`](data/samples/java-2m.json) (`src/sample_conflicts.py --ids`). The list pins each conflict by merge commit, file and region, so new merges pushed to the projects later do not change the sample; the script stops if any listed conflict is missing.
3. Puts the versioned answers of [`results/answers/`](results/answers/) (3 runs of Opus, 3 of Sonnet and MergeGen) next to these conflicts.
4. Regenerates the tables (`src/summary.py`, `src/report.py`) and compares them with the published ones.

Expected end:

```
== Tables
OK: the 22 public rows of results/summary.md were reproduced (/work/summary-public.md)

== Token-level analysis
OK: the 2 public sections of results/report.md were reproduced (/work/report-public.md)
```

The regenerated files are in `work/summary-public.md` and `work/report-public.md`. A failed check prints `FAILED:` and the rows that differ.

## Step 3: the demonstration (`demo`)

```bash
docker compose run --rm repro demo
```

The demonstration shown in class, on the 509 recent Java conflicts and the first run of each model: accuracy of each tool against the developer resolution (all conflicts and within MergeGen's length limits), time, tokens and cost, how often the tools agree, and conflicts where they disagree, with the code of each side and each answer. It starts:

```
=== 509 Java conflicts, same conflicts for every tool ===
'Equal' = exact match with the developer resolution after collapsing whitespace.
tool                  equal to dataset (all)        within MergeGen limits        mean time   tokens in/out         cost (USD)
claude-opus-5-5-r1    407/509 = 80% (76%-83%)       366/456 = 80% (76%-84%)          3.4s API  317424/141184    4.09 (0.0080/conflict)
claude-sonnet-5-5-r1  373/509 = 73% (69%-77%)       333/456 = 73% (69%-77%)          3.2s API  317424/157860    2.21 (0.0043/conflict)
MergeGen (course)     198/509 = 39% (35%-43%)       198/456 = 43% (39%-48%)          1.9s CPU  -                     0 (local)
```

The CSVs with every conflict are written to `work/demo/`.

## Step 4: run MergeGen again (`mergegen`)

Copy the course MergeGen folder (the content of `mergegen.zip`) to `work/mergegen/`, so that these files exist:

```
work/mergegen/mergegen_inference.py
work/mergegen/best_model.pt
work/mergegen/codet5-small-local/   (config.json, pytorch_model.bin, vocab.json, ...)
```

Then, for a quick check on the first 20 conflicts of each dataset (about 2 min):

```bash
docker compose run --rm repro mergegen --limit 20
```

and for every conflict (909, 30 to 45 min on CPU; resumable):

```bash
docker compose run --rm repro mergegen
```

For each dataset it runs the model on every conflict (`src/run_mergegen.py`, beam search, decoder started at `<s>`) and measures the length limits (`src/mergegen_limits.py`), then checks that **every answer is identical** to the versioned one. On the whole samples it also regenerates the tables with the new answers and compares them with `results/summary.md`, except the time per conflict, which depends on the CPU. Expected lines:

```
OK: 400 of 400 conflicts have the same output as results/answers/mergebert/mergegen.jsonl
OK: 509 of 509 conflicts have the same output as results/answers/java-2m/mergegen.jsonl
OK: the 18 public rows of results/summary.md were reproduced (/work/summary-mergegen-rerun.md)
```

The image has the exact versions used for the published answers (Python 3.10.22, torch 2.14.1 CPU, transformers 4.19.2). Beam search is deterministic: the published answers came out identical in three runs. On a CPU of another architecture (for instance Apple Silicon), floating-point differences may change a few answers; the check then lists them.

## Step 5: new Claude runs (`claude`)

Claude cannot be reproduced answer by answer: the models used reject `temperature`, so two runs differ (the 3 published runs per model differ by 1.3 percentage points on average, 2.1 at most). What can be checked is that a new run gives a similar accuracy.

Put the key in a `.env` file at the repository root (never commit it; `.env` is ignored by git):

```bash
cp -n .env.example .env    # then set ANTHROPIC_API_KEY=... (if .env already exists, add that line to it)
```

Then, for instance, Opus on the first 20 recent Java conflicts (a few cents):

```bash
docker compose run --rm repro claude --limit 20
```

Options: `--dataset java-2m|mergebert` (default `java-2m`), `--model claude-opus-5-5|claude-sonnet-5-5` (default Opus), `--runs N` (default 1), `--limit N` (default: the whole sample), `--workers N` (parallel requests, default 4). A whole run costs about **US$ 4 with Opus and US$ 2 with Sonnet** (509 conflicts) and takes about 10 min. Each new run is saved as `<model>-r<k>` in `work/claude-<dataset>/`, so running the command again adds a run; if some requests fail (rate limit, credit), the command stops and running it again retries only those.

It prints the exact match of the new runs and the published one (with `--limit`, only those conflicts count, so expect a wider interval):

```
== Exact match of the new runs (full tables in /work/summary-claude-java-2m.md)
| Dataset | Conflicts | MergeGen | claude-opus-5-5 (mean of runs, min-max) |
|---|---|---|---|
| Java, last 2 months | 20 | 35.0% (18%-57%) | 80.0% (80.0%-80.0%), 1 runs |

== Published exact match (results/summary.md, 3 runs per model, all conflicts of the sample)
| Dataset | Conflicts | MergeGen | claude-opus-5-5 (mean of runs, min-max) | claude-sonnet-5-5 (mean of runs, min-max) |
|---|---|---|---|---|
| Java, last 2 months | 509 | 38.9% (35%-43%) | 80.1% (79.8%-80.6%), 3 runs | 73.7% (73.3%-74.1%), 3 runs |
```

The prompt is in [`prompts/`](prompts/); the settings (adaptive thinking, effort `medium`, `max_tokens` 16000) are in [`src/run_claude.py`](src/run_claude.py).

## Unit tests

```bash
docker compose run --rm repro test
```

## Without Docker

`reproduce.sh` runs on any Linux or macOS machine with bash, git and curl. It needs two Python environments: Python 3.15 with `docker/main.lock` (or Python 3.10+ with `requirements.txt` for everything but new Claude runs) and Python 3.10 with `docker/mergegen.lock` and `torch==2.14.1` (CPU) for MergeGen. Point to them with environment variables; data goes to `../reproduce` unless `WORK` is set:

```bash
PYTHON=.venv/bin/python MERGEGEN_PYTHON=.venv-mergegen/bin/python WORK=work ./reproduce.sh tables
```

`tables` also accepts data already on disk: `--mergebert DIR` (extracted Zenodo dataset), `--java-clones DIR` or `--java-mined DIR` (a run folder already mined from the clones).

## Troubleshooting

| Problem | Fix |
|---|---|
| `permission denied` writing to `/work` | Create `work/` yourself before the first run (`mkdir work`); on Linux, put your `UID` and `GID` in `.env` as in step 0. |
| The Zenodo download is slow | Zenodo often serves at a few hundred KB/s; `fetch` resumes where it stopped. A copy of the extracted dataset can be used instead: put it in `work/fse2022/` (with `automated-analysis-data/Java/`). |
| `... conflicts of data/samples/java-2m.json are not in ...` | Run `fetch` again (it fetches merge commits missing from a clone), delete `work/java-recent/` and run `tables` again. If it persists, a project removed those commits from GitHub for good. |
| `best_model.pt not found` | The course MergeGen folder must be in `work/mergegen/` (step 4). |
| `credit balance is too low` or `authentication_error` | The API key in `.env` has no credit or is wrong; run the same command again after fixing it. |

## Clean up

```bash
rm -rf work                                  # data, clones and run folders
docker image rm mergegen-llm                 # the image
```

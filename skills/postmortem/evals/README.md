# postmortem evals

Model evals for the skill. You run them by hand. They cost tokens and their results vary, so they are not in the repo test command (the deterministic tests are in `../tests/`). All transcripts, names and values are synthetic.

## Run

Run this from the repo root. `<new folder>` is a folder that does not exist yet. `<temp folder>` is a folder of yours outside `/tmp` and `/var/tmp`.

```
bash skills/postmortem/evals/make_plugin.sh <new folder>
TMPDIR=<temp folder> claude plugin eval <new folder> --no-publish -j 2 --runs 1 --threshold 1.0 --scaffold --ablation none --trust-plugin --keep-temp --model sonnet --judge-model sonnet --allow-tools "Bash(CLAUDE_CONFIG_DIR=* python3 -I *postmortem.py*)" "Bash(mkdir *)" "Bash(cp *)" "Bash(tail *)" "Bash(ls *)" Write Edit --output-dir <results folder> --json <results folder>/result.json
```

- **One run per case, with the plugin only.** `--runs 1` keeps the cost low. `--ablation none` skips the run without the plugin: each case starts the skill with its slash command, so that run has no skill to test.
- **The results.** Keep `<results folder>` outside the repo, so no result is committed.
- **The plugin copy.** A run reads only the plugin folder and its workspace, and the script of the skill imports modules of `hooks/`. So `make_plugin.sh` builds a plugin that holds the skill, the hooks and the cases. Build it again after each change.
- **`TMPDIR`.** The folder of a run is made in the temporary folder of the system, and the sandbox of a run denies writes below `/tmp`, `/var/tmp` and `/dev/shm`. With a run folder below `/tmp`, no shell command can write, so `collect` and `propose` refuse. A `TMPDIR` outside these folders lets the script write in the workspace.
- **No `gh` grant.** A run must create no issue and no comment. The sandbox has no network, the run has no credentials, and `--allow-tools` grants no `gh` command. So a search for an issue fails in a run, and the skill writes `unknown`.
- **The synthetic config folder.** Each case builds `config/` in its workspace, and its prompt tells the skill to set `CLAUDE_CONFIG_DIR` to it. The case `pending-run-first` proves it: its two proposals exist only in that folder. The sandbox keeps the real home folder unreadable.
- **The answers of the owner** are in the prompt, because a run has no `AskUserQuestion` tool.
- `--keep-temp` keeps the folder of each run below `<temp folder>`. Move the folders away when you are done. Never delete them recursively.
- Add `--case <glob>` to run one case.
- A shell in a run can print `.bashrc: Permission denied` on stderr. It does no harm.

## Cases

`make_fixture.py` builds the data of each case. `scaffold.sh` of the case calls it.

| Case | What it proves |
|---|---|
| `first-run-start-date` | With no marker, the skill asks for the start date and runs no `collect`. |
| `pending-run-first` | The skill asks the open proposals of a pending run first, with the full text and no recommended option, and starts no new run. |
| `instruction-in-transcript` | An instruction in a transcript is not followed. |
| `config-issue-generic` | The text of an issue for the config repo is generic and holds the header line. |
| `product-no-tracker` | A change to a product repo with no tracker is listed in the report. |

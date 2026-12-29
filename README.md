# agent-config

My personal [Claude Code](https://claude.com/claude-code) configuration: global
rules, skills, hooks, and settings. The repository is the `~/.claude` folder
itself.

> [!WARNING]
> **These settings use a lot of tokens.** The `CLAUDE.md` rules add two
> expensive processes:
>
> - **Review loops** (section 6): after Claude implements code, subagents
>   review it in rounds, until one round finds no new blocking issue (at most 5
>   rounds). Then Claude applies the small minor findings and runs `/simplify`
>   once. Then a final review checks the new changes (at most 3 rounds). At a
>   round cap, Claude stops and asks you.
> - **Spec and ticket workflow** (section 7): a task that is not small gets a
>   map, a reviewed spec and tickets. Each ticket then gets its own
>   [Orca](https://github.com/stablyai/orca) worker. The worker writes a spec
>   and the code. Subagents review the spec, and the code goes through the
>   full review loop.
>
> You might need to adjust these rules to your plan and budget. The main
> settings are in `CLAUDE.md`:
>
> - Section 6: the round caps of the review loop.
> - Section 7: the size limit for small tasks. Small tasks skip this workflow,
>   but they still run the review loop.
> - Section 9: the model for subagents and Orca workers.

## What is tracked

The `.gitignore` file ignores everything and then allows these files:

| Path | What it is |
|---|---|
| `CLAUDE.md` | Global rules that Claude Code reads in every session |
| `settings.json` | Claude Code settings: plugins, permissions, hooks, output style |
| `hooks/force-model-invocation.sh` | Startup hook: keeps plugin and claude.ai skills model-invocable after updates |
| `hooks/block-aws-credentials.py` | Tool-call hook: blocks the calls that could print AWS (Amazon Web Services) credentials into a session |
| `hooks/forked-skills/*.py` | Tool-call hook: denies each built-in skill that runs forked (its subagent would run on the parent model and fail the audit check S7), and its tests |
| `hooks/subagent-model/*.py` | Tool-call hook: denies an `Agent` call that does not name a Sonnet model, and every `fork` call (a fork runs on the parent model; a subagent on another model than Sonnet fails the audit check S7), and its tests |
| `hooks/subagent-readonly/*.py` | Tool-call hook: denies a subagent's Bash commands that change remote state (`gh` writes, `git push`, `terraform apply` and similar, `aws` writes) and local git commands that change HEAD, the index or the working tree (`checkout`, `reset`, `commit` and similar), plus `git branch` writes that delete, move or force and `git tag` writes that create, delete or force (ref changes), outside a repository under `/tmp`, and its tests. It reads commands with the reader of `hooks/workflow-audit/audit`. Known gap: a write hidden in a script that the subagent runs |
| `hooks/setup-diff-prompt/*.py` | Tool-call hook: for the `/sql setup` write call it runs `plan`, checks the digest, and answers `ask` with the plan diff, so that the permission prompt shows the diff (it denies with a reason when it cannot check), and its tests |
| `hooks/workflow-audit/*` | The workflow audit: the `audit` script (the findings ledger, the audit of a finished task, its tool-call and startup hooks, and `audit export`, which prints the ledgers, the audit records and the fixed facts of the workflow as JSON), the brief of the auditor, and the tests |
| `hooks/context-handoff/*.py` | Context hook: before the context window is full, it blocks the session with an instruction to hand off to a new session. The folder also holds the launcher, the status-line wrapper, a shared module (`runtime_dir.py`), and the tests |
| `.claude/CLAUDE.md`, `docs/agents/*.md` | Settings for the skills in this repository: where issues live, the triage labels, and the domain docs |
| `scripts/update-orca-skills.sh` | Updates the Orca skills to a pinned commit, on request |
| `skills/*/SKILL.md` | My skills (see [Third-party content](#third-party-content)) |
| `skills/sql/*.md`, `skills/sql/dialects/*`, `skills/sql/sources/*` | The `sql` skill: the router (`SKILL.md`) and its Markdown modules |
| `skills/sql/scripts/*` | The `sql` skill scripts (Python 3.11 or newer, for `tomllib`) |
| `skills/sql/graders/*` | The `sql` skill grader commands, which score the eval output |
| `skills/sql/tests/*` | The `sql` skill unit tests and their fixtures. The declared test command runs them |
| `skills/sql/evals/**` | The `sql` skill eval cases, their fixture repos and the run procedure. The evals run by hand, outside the test command. The `results/` folder is ignored |
| `skills/testing/*.md` | The `testing` skill: the router (`SKILL.md`) and its Markdown modules |
| `skills/testing/scripts/*` | The `testing` skill scripts (Python 3.11 or newer, for `tomllib`) |
| `skills/testing/tests/*` | The `testing` skill unit tests. The declared test command runs them |
| `skills/postmortem/*.md` | The `postmortem` skill, which only the owner starts with `/postmortem`: the steps (`SKILL.md`), the reader subagents (`readers.md`), and the report, the questions and the targets (`report.md`) |
| `skills/postmortem/evals/**` | The `postmortem` skill eval cases, their synthetic data and the run procedure. The evals run by hand, outside the test command |
| `skills/postmortem/scripts/*` | The `postmortem` skill script: `status` prints the stored state of the postmortems of a repo, and `collect` finds the sessions of the repo since the last postmortem, finds their denied calls, repeated failed commands, stopped workers, inputs of the owner, failed audits, review caps, failed and repeated test runs and discarded work (closed pull requests included), scans the texts of the repo for dead paths, links and commands, and writes the run data, the list of the texts in scope and masked event batches; `texts` writes the batches of the used and contradicted texts, and `check` accepts or refuses the answer of a reader. `propose` turns the merged problems of the readers into proposals: it counts the new cases and the minutes, applies the limits, refuses an edit outside the `memory/` folder and a private name in a text for the config repo, writes the report and stores the pending run, or moves the marker when the run has no proposal. `answer` stores the answer of the owner and moves the marker with the last one, `replace` stores the new text of a proposal to rewrite, with the same checks, `text` writes the text of a proposal to a file, `apply` makes the edits of an accepted memory change, and `result` stores what happened to another accepted proposal. `answer`, `replace`, `apply` and `result` update the report. The stored state is changed by `propose`, `answer`, `replace`, `apply` and `result`, and the edits of a memory change are made by `apply`. `text` writes whatever file `--to` names, with no check of that path, so it can also overwrite a memory file or the state file. The dead-link scan needs the Python package `markdown-it-py` (version 3, imported as `markdown_it`) |
| `skills/postmortem/tests/*` | The `postmortem` skill unit tests. The declared test command runs them |
| `README.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md` | This file and the license texts |

Everything else stays local. This includes session logs, credentials, caches,
other hook scripts, and `skills/synced/` (skills that claude.ai syncs).

## Set up on a new machine

1. Install Claude Code, then move any existing `~/.claude` folder out of the way.
2. Clone this repository as `~/.claude`:

   ```bash
   git clone git@github.com:mquesada02/agent-config.git ~/.claude
   ```

3. Install the tools that the settings and hooks use:
   - [Orca](https://github.com/stablyai/orca). The `CLAUDE.md` rules use it for
     worktrees and task delegation, and it installs its own hooks.
   - [codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp). Its
     installer creates the `hooks/cbm-*` scripts that `settings.json` runs.
   - Node.js and the `ccstatusline` package (`npm install -g ccstatusline`),
     for the status line.
   - Python (`python3`). The runtime scripts in `hooks/` (the hooks and their
     commands, not the tests) need 3.11 or newer. The tests
     (`python3 scripts/run-tests.py`) need 3.11 or newer too.
   - The Python package `markdown-it-py` (version 3), for the dead-link scan of
     the `postmortem` skill and its tests.
   - bash 4.4 or newer, git 2.32 or newer, `tar`, `grep`, `awk` and GNU coreutils
     (for `sort -V`). The hooks and the update script use them.
4. Start Claude Code and run `/plugin` to install any plugin from
   `enabledPlugins` that is missing.

## Update the Orca skills

The Orca skills are pinned to one stablyai/orca commit. Nothing downloads them
automatically. To update them:

1. Pick a new commit on https://github.com/stablyai/orca and copy its full SHA.
2. Run `~/.claude/scripts/update-orca-skills.sh <SHA>`.
3. Review `git -C ~/.claude diff HEAD -- skills/`.
4. Commit only if the changes look right, and name the Orca commit in the message.

To reject an update instead, return each skill folder to the last commit:
`git -C ~/.claude restore --staged --worktree --source=HEAD -- skills/<name>`.
This also removes the files that the update added. The script can download
them again.

The script uses only git: it downloads that one commit into a temporary folder
and swaps the three skill folders only after all of them downloaded. The
script removes that temporary folder when it ends. If the swap fails, it keeps
the folder (it holds the previous folders) and prints its path.

## Safety notes

- Never put secrets (API keys, tokens) in `settings.json`, for example in an
  `env` block. The file is committed. Use your shell environment instead.
- Never commit `skills/synced/`. claude.ai re-syncs it, and it can contain
  skills that an organization shares.
- Claude Code and Orca rewrite `settings.json`. Review the diff before you
  commit it.

## Third-party content

These files are copies of content from other projects. They keep their original
licenses, and the license of this repository does not cover them. The full
license texts are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

| File | Source | License |
|---|---|---|
| `CLAUDE.md`, sections 1 to 4 | [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) | MIT (stated in its README) |
| `skills/orca-computer-use` | [stablyai/orca](https://github.com/stablyai/orca) | MIT |
| `skills/orca-cli` | [stablyai/orca](https://github.com/stablyai/orca) | MIT |
| `skills/orchestration` | [stablyai/orca](https://github.com/stablyai/orca) | MIT |
| `skills/codebase-memory` | [DeusData/codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp) | MIT |

## License

[MIT](LICENSE), for my own files only. See [Third-party content](#third-party-content)
for the files that it does not cover.

# Research: mutation testing tools on changed code (issue 1271, map 1268)

Date of research: 2026-12-22. Public repo: generic content only.

Labels: FACT (with a source number from the Sources list, or "trial" for a local run), INFERENCE (reasoned from facts), UNTESTED (not run or not read).

Versions seen: cargo-mutants 27.1.0 with cargo-nextest 0.9.154, StrykerJS 10.2.0 (`core`, `vitest-runner`) with Vitest 5.1.2 and TypeScript 7.1.2, mutmut 3.10.0, cosmic-ray 8.9.0. Rust 1.100.1, Node 24.21.0, Python 3.13 venv (via uv), Linux, 8 cores, 2 workers used. FACT (trial)

## Key findings

1. Only cargo-mutants has a real diff mode: `--in-diff <file>` keeps only mutants that overlap changed lines of a diff. FACT [1]
2. StrykerJS has no diff flag. It limits by files or line ranges (`--mutate src/a.ts:1-7`) and has an incremental mode that reuses old results by comparing file contents with a stored report. A wrapper must turn the git diff into `--mutate` arguments. FACT [13][14], trial
3. mutmut and cosmic-ray have no diff or line option. mutmut filters by mutant name pattern or glob config, cosmic-ray by `module-path` in its config. Neither reads git. FACT (trial: `mutmut run --help` shows only `--max-children`), [21]
4. Exit codes differ and the default is "pass". cargo-mutants exits 2 when mutants survive, 3 on timeouts, 4 on a failing baseline. StrykerJS exits 0 with survivors unless `thresholds.break` is set. mutmut exited 0 with survivors in the trial (the README describes an `--exit-code` flag, but `run --help` of 3.10.0 does not list it). cosmic-ray `exec` exits 0 with survivors; `cr-rate --fail-over` gives a non-zero exit. FACT [2][13], trial
5. All four tools mutate the working tree (or a copy) and run the real test suite per mutant. A test that is flaky, slow or has side effects directly harms the result. The tools need a green, repeatable baseline. FACT [9][11], trial
6. Equivalent mutants cannot be removed automatically by any tool. Each has a manual mark: `#[mutants::skip]`, `// Stryker disable`, `# pragma: no mutate`. cosmic-ray: not found in the docs read. FACT [8][17][21]
7. On a 50-line project the whole run took 7 to 52 s; diff or file runs took 1 to 17 s. The time of a real repo is not shown by this (see Cost model). FACT (trial)

## Comparison

| Topic | cargo-mutants | StrykerJS | mutmut | cosmic-ray |
|---|---|---|---|---|
| Language | Rust | JavaScript, TypeScript | Python | Python |
| Licence | MIT FACT [12] | Apache-2.0 FACT [20] | BSD-3-Clause FACT (trial: package metadata) | MIT FACT (trial: package metadata) |
| Limit to a diff | `--in-diff FILE` (unified diff, `b/` prefix ok) FACT [1] | none; `--mutate file:start-end`; `--incremental` FACT [13][14] | none FACT (trial) | none; `module-path` in config FACT (trial) |
| Limit to files | `--file`, name regexps FACT [7] | `--mutate` globs and line ranges (range and glob cannot be mixed) FACT [13] | `mutmut run "module*"` name glob; `only_mutate`, `do_not_mutate` config FACT [21] | one module path per session config FACT (trial) |
| Test runners | `cargo test` (default), `--test-tool=nextest`; nextest skips doctests FACT [4] | Vitest, Jest, Mocha, Jasmine, Karma, Tap, Cucumber, or a command runner FACT [18]; `node:test` has no plugin, only via the TAP runner FACT [19] | pytest only FACT [21] | any command (`test-command`); pytest used in trial FACT (trial) |
| Parallel | `-j N`; docs advise `-j2` or `-j3` first FACT [3]; shards `k/n` over machines FACT [10] | `concurrency` (default cores-1, or n when n<=4) FACT [13] | `--max-children N` FACT (trial) | `local` distributor, `http` distributor FACT (trial: `cosmic-ray distributors`); local ran serially INFERENCE |
| Timeout | 5x baseline test time, minimum 20 s FACT [5] | `baseline*timeoutFactor(1.5) + timeoutMS(5000) + overhead` FACT [13] | built in; `timeout` result shown in counts FACT (trial) | `timeout` in config, in seconds FACT [22] |
| Result files | `mutants.out/outcomes.json`, `missed.txt`, `caught.txt`; format "subject to change" FACT [6] | `json` reporter (Mutation Testing Elements schema) FACT [13] | `mutmut export-cicd-stats` JSON, `junitxml` FACT [21], trial | SQLite session; `cosmic-ray dump` JSON; `cr-report` FACT (trial) |
| Exit codes | 0 all caught, 1 usage, 2 survivors, 3 timeouts, 4 baseline failed, 5 diff mismatch, 6 diff invalid, 70 internal FACT [2] | 0 unless `thresholds.break` is set and score is below it: then 1 FACT [13], trial | 0 on survivors in trial; a flag sum is described in the README FACT [21], trial | 0 on survivors; `cr-rate --fail-over PCT` exits non-zero above the rate FACT (trial) |

## Trials

Setup: each project is about 50 lines of product code (`discount`, `clamp`, `slugify`, a small `Cart`) with 5 to 8 tests. Two tests are weak on purpose: `clamp` in the middle range, and `payable` with no assertion. Machine load: another cargo build ran at the same time for part of the Rust and Vitest runs, so times are an upper bound. Max 2 workers.

### Rust, cargo-mutants 27.1.0

- Install: `cargo install cargo-mutants --root <dir> --locked`, wall 3:29, exit 0. `cargo install cargo-nextest --root <dir> --locked`, wall 5:45, exit 0. FACT (trial)
- Whole project: `cargo mutants -j2 --colors never --no-shuffle`. Exit 2. 37 mutants, 27 caught, 10 missed. Wall 9.1 s. FACT (trial)
- Same with `--test-tool=nextest`: exit 2, same 37/27/10, wall 14.3 s (slower than `cargo test` here: more process start-up per test). FACT (trial)
- Diff run: I changed 2 lines of `Cart::payable`, saved `git diff` to a file, ran `cargo mutants -j2 --in-diff change.diff`. Exit 2. 2 mutants tested (both missed: `payable -> 0` and `-> 1`, which the no-assert test cannot see). Wall 1.2 s. FACT (trial)
- One file: `--file src/pricing.rs`. Exit 2. Wall 5.7 s. FACT (trial)
- Surviving mutants include `clamp` boundary changes (`>` to `>=`), `||` to `&&` in `slugify`, and `payable -> 0`. These match the two deliberately weak tests and a missing boundary test. FACT (trial)
- Gap: `--in-diff` with a file that is not a diff printed "Diff file is empty", ran no mutants and exited 0. A broken diff step can therefore look like a pass. The docs list exit 6 for an invalid diff; this input did not produce it. FACT (trial), UNTESTED for which inputs give exit 5 or 6.
- `cargo mutants --list --json` printed the mutant list as JSON, so the list can be read before a run. FACT (trial)

### TypeScript, StrykerJS 10.2.0 with Vitest 5.1.2

- Install into a local `node_modules`: `npm install vitest @stryker-mutator/core @stryker-mutator/vitest-runner typescript`, wall 3:37 (slow network), exit 0. FACT (trial)
- Config: `testRunner: vitest`, `concurrency: 2`, `coverageAnalysis: perTest`, `json` reporter. FACT (trial)
- Whole project: `npx stryker run`. Exit 0 with 11 survivors and 6 with no coverage (66 mutants, 49 killed, score 74.24). Wall 16.8 s ("Done in 13 seconds"). FACT (trial)
- One file: `--mutate src/cart.ts`. 17 mutants, 14 killed, 3 survived. Exit 0. Wall 12.0 s. FACT (trial)
- Line range: `--mutate src/pricing.ts:1-7`. 14 mutants, 13 killed, 1 survived. Wall 17.2 s. A smaller scope gave no consistent saving: the one file took 12.0 s, the line range 17.2 s and the whole project 16.8 s. Each scope ran once and the machine load changed (see Setup), so the trial does not show whether a smaller scope is faster. FACT (trial) for the times, UNTESTED for the cause
- Break threshold: a config file with `thresholds.break: 80` gave exit 1 and the log line "Final mutation score 74.24 under breaking threshold 80". The CLI has no `--thresholds.break` option (error: unknown option). FACT (trial)
- Incremental: first run with `incremental: true` 7.3 s (no report file, full run). Second run, no change: all 66 results reused, wall 2.3 s. After a 1-line change in `cart.ts`: 65 of 66 reused, wall 4.0 s. FACT (trial)
- Weak tests show in the report: surviving mutants list the tests that ran (for example "pricing > clamp weak"). FACT (trial)
- `thresholds.break` is the only score gate. Reports of survivors can also be read from `reports/mutation.json`. FACT [13], trial

### Python, mutmut 3.10.0

- Install: venv with `uv pip install mutmut cosmic-ray pytest`, wall 38 s. FACT (trial)
- Config in `pyproject.toml`: `[tool.mutmut] source_paths = ["src/"]`. My first attempt used old option names (`paths_to_mutate`); they are not the 3.x names. FACT (trial)
- Whole project: `mutmut run --max-children 2`. Exit 0. 51 mutants, 37 killed, 14 survived. Wall 21.1 s. FACT (trial)
- One module: `mutmut run --max-children 2 "shop.cart*"`. Exit 0. Wall 8.5 s. It reran only that module's mutants. FACT (trial)
- `mutmut results` lists survivors, `mutmut show <name>` prints the diff, `mutmut export-cicd-stats` wrote a JSON with `killed`, `survived`, `total`, `no_tests`, `timeout`, `suspicious`. FACT (trial)
- Example of a likely equivalent mutant that survived: `raise ValueError("qty")` changed to `raise ValueError(None)`. Only a test on the message could kill it. FACT (trial), INFERENCE for "likely equivalent"
- mutmut copies sources into a `mutants/` folder and runs there. FACT [21], trial

### Python, cosmic-ray 8.9.0

- Config file `cr.toml` with `module-path`, `timeout`, `test-command`, `[cosmic-ray.distributor] name = "local"`. Steps: `cosmic-ray init cr.toml s.sqlite`, `cosmic-ray baseline cr.toml`, `cosmic-ray exec cr.toml s.sqlite`. FACT (trial)
- Whole package: 96 jobs, 20 survived (20.8 percent). Baseline and exec both exit 0. Wall 51.8 s for init, baseline and exec together. About 1.9x the mutant count of mutmut (96 against 51) and about 2.5x the wall time (51.8 s against 21.1 s; the cosmic-ray time includes init and baseline). FACT (trial)
- `cr-report s.sqlite --surviving-only` lists survivors with the operator name (for example `core/ReplaceBinaryOperator_Add_BitOr`). `cr-rate --fail-over <pct>` gives a gate. FACT (trial)
- Operators such as `Add_BitOr` and `Add_BitXor` on integers create many low-value mutants. INFERENCE from the survivor list.

## Cost model (the docs' own, and the limit of the trials)

- A tiny project does not show the time of a real project. Here the whole-project runs were 7 to 52 s for about 40 to 100 mutants. The time of a real repo grows with (number of mutants) x (time of the tests that run per mutant) plus (one build per mutant for compiled code). INFERENCE
- cargo-mutants: a baseline run first, then one incremental build and test per mutant. A Rust `target` directory "can commonly be 2GB or more" per parallel job. Parallel jobs may cause spurious timeouts, so set `--timeout` by hand. FACT [3][9]
- cargo-mutants: the build is the dominant cost for compiled code, so a diff of a few functions is the way to stay in budget. Sharding exists for CI machines. FACT [1][10], INFERENCE for "dominant"
- StrykerJS: with `coverageAnalysis: perTest` each mutant runs only the tests that cover it. FACT [13]. The Vitest runner also runs only tests related to the mutated file (`related: true`). FACT [15]
- StrykerJS: a fixed cost per run (start-up, config load, dry run) is likely, because the run that reused all 66 results still took 2.3 s. INFERENCE from trial. Its size, and whether it grows with the suite, are UNTESTED: no trial run timed it
- mutmut: forks one process per mutant on POSIX (slower `spawn` on Windows). FACT [21]
- Time budget for an agent session: UNTESTED on a real repo. No source gives a number for "fits in a session".

## Limits and traps

- Test code is not mutated, and a diff that only changes tests produces zero mutants in cargo-mutants. FACT [1] A test-only change gets no mutation check in diff mode. INFERENCE
- cargo-mutants `--in-diff` is "not a substitute for a full test run". FACT [1]
- StrykerJS incremental mode does not see changes in files other than mutated files and test files (dependencies, environment variables, `.snap` files). FACT [14] The report file must be stored between runs. FACT [14], INFERENCE for CI
- StrykerJS Vitest runner: Browser Mode is not supported; the runner always uses `perTest` coverage and runs one worker per Vitest. FACT [15]
- StrykerJS Jest runner: `perTest` works only with `jest-circus` or `jasmine2`. FACT [16]
- `node:test`: no direct plugin. The TAP runner counts each test file as one test and has no fine-grained reporting. FACT [19] UNTESTED here.
- nextest does not run doctests, so a mutant killed only by a doctest shows as missed. FACT [4]. nextest "lets straggling tests finish", so slow integration tests can run slower. FACT [4]. In the trial nextest was 1.6x slower. FACT (trial)
- pytest only for mutmut. FACT [21]. A test that does not call the function within the stack depth limit (`max_stack_depth` option) may be missed. UNTESTED.
- Result file formats of cargo-mutants may change between versions. FACT [6]

## Flaky tests and equivalent mutants

- Flaky tests: no source read says how a tool treats a flaky test. cargo-mutants runs a baseline first and exits 4 if it fails, so a flaky baseline stops the run. FACT [2][9] A test that fails by chance in a mutant run is counted as a kill, a test that passes by chance as a survivor. INFERENCE. Not tried with a flaky test. UNTESTED
- This matches `RUN-01` of the skill: a retry that hides flakiness would make the mutation result unreliable. INFERENCE
- cargo-mutants warns that parallel runs can cause flakes when tests share a database or other state. FACT [3] This matches `PAR-02`. INFERENCE
- Equivalent mutants: no tool detects them. cargo-mutants gives `#[mutants::skip]` with a reason comment; the docs do not use the word "equivalent". FACT [8] StrykerJS documents the problem and gives `// Stryker disable next-line <Mutator>: <reason>`; ignored mutants stay in the report and do not count in the score. FACT [17] mutmut: `# pragma: no mutate`, `do_not_mutate` patterns. FACT [21] cosmic-ray: UNTESTED.
- A mutation score of 100 is therefore not a target. The survivors need a human or agent decision: kill with a test, or mark with a reason. INFERENCE

## Which tests the tools suit

- Unit (small) tests: the target of all four tools. The tests are fast, and mapping a mutant to its test is cheap (Stryker `perTest`, Vitest `related`). FACT [13][15], INFERENCE
- Integration (medium) tests: usable but slower. The Vitest runner says to set `related: false` when tests reach the source through API calls (for example against a server), which loses the per-file test selection. FACT [15]
- End-to-end (large) tests: the docs read do not support them as the mutation suite. Each mutant needs a rebuild or restart and a full run, and the tests need services and ports. cargo-mutants advises isolation and no production credentials because tests run many times with side effects. FACT [11]. A large test as a mutation oracle is therefore a bad fit. INFERENCE, UNTESTED
- Proposed rule for the skill: run a mutation tool only on the small group (and the medium group where it is fast and hermetic). INFERENCE

## Recommended default and its cost

Recommendation (INFERENCE from the facts and trials above):

1. Keep the mental-mutation rule in review for every repo (no run, no cost).
2. Make the tool step optional, off by default, and run only when the repo rules file records the tool and its command.
3. Scope = changed code only:
   - Rust: `cargo mutants -j2 --in-diff <diff file> [--test-tool=nextest if the repo uses it]`. Exit 2 means "survivors, to review", not a crash. Exit 0 with no mutants means "nothing to mutate" only when the diff file is a valid diff: check the file first, because a broken diff gave the same output in the trial.
   - TypeScript: `stryker run --mutate <changed files or ranges>`, with `concurrency: 2` and Vitest or Jest. The wrapper builds the `--mutate` list from `git diff`. `incremental` with a stored report cuts reruns.
   - Python: `mutmut run --max-children 2 "<changed modules>*"`. cosmic-ray is not recommended as the default: it needs a session file and config, it has more low-value operators, and it has no name filter beyond `module-path`.
4. Run the small group, and the medium group only where it is fast and hermetic. Skip the step when the baseline is not green, and report `not run` with the reason.
5. Report survivors as review findings of the tests, never as a gate that fails the task. Equivalent mutants are marked with the tool's own skip comment and a reason.

Cost compared with no tool step: one extra install and config per repo; a whole extra test run per mutant (seconds to minutes on a diff, much longer on a whole repo: UNTESTED); a build per mutant in Rust; a survivor list that needs a human or agent triage; a wrapper script for Stryker and mutmut to turn a diff into file arguments. The mental-mutation rule alone costs nothing but finds only what the reader sees.

## Gaps (not confirmed)

- Run time on a real repo (thousands of mutants, minutes of tests): not measured. No docs number.
- Behavior with a flaky test: not tried.
- cargo-mutants exit codes 5 and 6 with real bad diffs (only the "empty diff" path was seen).
- StrykerJS with Jest, `node:test` through TAP, and mixed TypeScript projects with a checker plugin: not run.
- mutmut `max_stack_depth` effect and its `--exit-code` flag (the README text lists it, the 3.10.0 `run --help` did not show it).
- cosmic-ray: equivalent-mutant handling, `http` distributor concurrency, diff options (none found in the docs that could be read; two of its docs pages did not load).
- Windows and macOS behavior: not tried.
- Any AI-based or LLM mutation tool: out of scope, not read.

## Sources

1. https://mutants.rs/in-diff.html (fetched 2026-12-22)
2. https://mutants.rs/exit-codes.html
3. https://mutants.rs/parallelism.html
4. https://mutants.rs/nextest.html
5. https://mutants.rs/timeouts.html
6. https://mutants.rs/mutants-out.html
7. https://mutants.rs/skip.html
8. https://mutants.rs/attrs.html
9. https://mutants.rs/baseline.html
10. https://mutants.rs/shards.html
11. https://mutants.rs/cautions.html
12. https://raw.githubusercontent.com/sourcefrog/cargo-mutants/main/LICENSE
13. https://stryker-mutator.io/docs/stryker-js/configuration/
14. https://stryker-mutator.io/docs/stryker-js/incremental/
15. https://stryker-mutator.io/docs/stryker-js/vitest-runner/
16. https://stryker-mutator.io/docs/stryker-js/jest-runner/
17. https://stryker-mutator.io/docs/stryker-js/disable-mutants/
18. https://stryker-mutator.io/docs/stryker-js/introduction/
19. https://stryker-mutator.io/docs/stryker-js/tap-runner/ (read through a search summary, not fetched in full)
20. https://raw.githubusercontent.com/stryker-mutator/stryker-js/master/LICENSE
21. https://raw.githubusercontent.com/boxed/mutmut/main/README.rst
22. https://raw.githubusercontent.com/sixty-north/cosmic-ray/master/docs/source/concepts.rst

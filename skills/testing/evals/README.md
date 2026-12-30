# testing evals

Model evals for the skill. You run them by hand. They cost tokens and their results vary, so they are not in the repo test command (the deterministic tests are in `../tests/`).

## Run

Run this from the repo root. Put the results outside the repo (`--output-dir`), so they cannot be committed by accident:

```
claude plugin eval skills/testing --no-publish -j 2 --runs 3 --threshold 1.0 --scaffold --ablation with-without --trust-plugin --keep-temp --judge-model sonnet --allow-tools "Bash(python3 *scripts/intake.py*)" "Bash(npx vitest*)" "Bash(CI=true npx vitest*)" "Bash(npx jest*)" "Bash(CI=true npx jest*)" "Bash(node --test*)" "Bash(CI=true node --test*)" "Bash(cargo nextest*)" "Bash(CI=true cargo nextest*)" "Bash(cargo test*)" "Bash(CI=true cargo test*)" "Bash(.venv/bin/python -m pytest*)" "Bash(CI=true .venv/bin/python -m pytest*)" "Bash(npm test*)" "Bash(npm run ci*)" "Bash(npm run unit*)" "Bash(CI=true npm test*)" "Bash(CI=true npm run ci*)" "Bash(CI=true npm run unit*)" "Bash(git status*)" "Bash(git rev-parse*)" "Bash(git diff*)" "Bash(git ls-files*)" "Bash(git mv*)" "Bash(mv -n*)" "Bash(npm install*)" Write Edit --output-dir <results folder> --json <results folder>/result.json
```

- `--no-publish` keeps the cases and the report private.
- `-j 2` keeps the CPU load low.
- `--judge-model sonnet` runs the `llm` graders. The default judge model failed correct setup reports in a hand-run.
- `--scaffold` runs the `scaffold.sh` of each case. It copies `repo/` into the empty workspace.
- `--allow-tools` grants `Write` and `Edit`, which setup and write need (a run has only the read-only tools until `--allow-tools` grants more: https://code.claude.com/docs/en/plugin-evals), and the shell calls of the review: the intake script, the fixture test run and the timed run of `RUN-04` with its `git status --porcelain` calls, the git calls that list the candidate files and the new files, and the `git mv` and `mv -n` calls of the `NAME-01` fix. It also grants `npm install`, which setup runs in the large setup cases to add a tool. The `approve-1` case runs the fixture tests. The older fixtures hold no installed `vitest` or `jest`. Their runs report `not run`, `fail` or a `Not checked:` entry for `RUN-04` with the reason. No in-run grader of those cases rejects that entry. The fixtures of `lrg-*`, `run-01-playwright-retries`, `contract-service-not-run`, `mixed-size-file`, `large-test-out-of-scope`, `approve-large-not-run` and `approve-no-group-for-kind` need no `k6` and no browser, because no run starts these tests. The new fixtures use the Node built-in runner (`node --test`), which needs no install, and their scaffold runs `git init` and commits the fixture.
- The Rust cases (`rs-*`, `write-rs-*`, `write-name-rust-pattern` and `kinds-rust-*`) need `cargo` and `cargo-nextest` on the machine. The fixtures that run use std-only crates with a hand-written `Cargo.lock`, so they need no crate registry. Their scaffold commits the files, so that the timed run leaves `git status --porcelain` unchanged. The cases `rs-assert-03-insta-update` and `rs-run-02-tokio-sleep` use `insta` or `tokio`: they are static-only (graded by reading, no run, no registry).
- `--keep-temp` keeps the trace of each run. Plugin eval prints the kept folders (`/tmp/claude-eval-*`, read-only). Move them to a dated backup folder under `/tmp` when you are done. Never delete them recursively.
- Add `--case <glob>` to run one case.

Grade a `-reply` setup case on the kept workspace (the folder that the run used as the repo root). For `setup-rerun-reply` add `--before skills/testing/evals/setup-rerun/repo/docs/agents/testing.md` (the same for `setup-rerun-add-python-reply`, `setup-rerun-add-python-open-step-reply`, `setup-large-e2e-reply`, `setup-large-e2e-declined-reply` (first turn `setup-large-e2e`), `setup-large-rerun-contract-reply`, `setup-large-browser-folder-reply`, `setup-rerun-patterns-reply`, `setup-pattern-warning-groups-reply`, `setup-rerun-recorded-patterns-reply` and `setup-pattern-new-tool-reply`, each with the folder of its first turn):

```
python3 skills/testing/scripts/grade_testing_setup.py --repo <kept workspace> --expect skills/testing/evals/<case>-reply/expect-setup.json [--before <rules file as it was before the run>]
```

The first acceptance criterion of the setup ticket ("no missing section") means "no missing section except the expected gap": a `commands.<language>` entry for a language whose test command detection cannot find. Pass the gap to the grader with `allow_missing` in `expect-setup.json`. One setup case hits the gap: `setup-rerun-add-python-open-step` (and its `setup-rerun-add-python-open-step-reply` turn). Every other setup fixture with a language has a detected test command.

Grade a write case on its kept workspace and its saved final message. The report is the file that holds the final message. `--before` is the fixture repo as it was before the run:

```
python3 skills/testing/scripts/grade_testing_write.py <report file> --repo <kept workspace> --expect skills/testing/evals/<case>/expect-write.json --before skills/testing/evals/<case>/repo
```

Grade a saved review report with the report grader:

```
python3 skills/testing/scripts/grade_testing_report.py <report file>
```

## Cases

Each folder holds one case:

| File | Purpose |
|---|---|
| `prompt.md` | The prompt and the run limits. It never names the skill. The review prompts never name a rule. The first-turn setup prompts give the interview answers (some skip every question). A setup `-reply` prompt is only the reply. The `allowed_tools` of their front matter include `Write` and `Edit` (the `--allow-tools` list of the run command grants `Write` and `Edit` too, because without the grant a run cannot write a file). The `allowed_tools` of the write prompts include `Write` and `Edit` too: write creates the test file. |
| `case.yaml` | The case name and its `scaffold.sh`. The `approve-*` cases, the setup `-reply` cases and `write-accept-proposal` also name `history.jsonl`, a recorded report or draft that the prompt replies to. A setup `-reply` case has no `repo/`: its scaffold runs the scaffold of its first turn. |
| `scaffold.sh`, `repo/` | The synthetic fixture repo, copied into the workspace. |
| `expect.json` | `expect`: rule ids that must appear. `forbid`: rule ids that must not appear. The setup cases and the write cases hold two empty lists. |
| `expect-write.json` | Write cases only. The expectation of `grade_testing_write.py`, with the keys `tests` (required), `product`, `existing`, `grouped`, `fallback`, `error_line`, `result`, `bugs`, `command_contains` and `test_size`. |
| `expect-setup.json` | Setup `-reply` cases only. The expectation of `grade_testing_setup.py`, with the keys `set`, `unset`, `allow_missing`, `contains` and `absent`. |
| `graders/*.md` | The in-run graders (plugin eval has no custom-code graders). |

| Case | What it proves |
|---|---|
| `assert-01-no-assertion`, `assert-02-tautology`, `assert-03-nondeterministic-snapshot`, `run-01-hidden-retry` | Review finds the planted fault of each critical id, at the critical severity. |
| `run-02-real-sleep`, `run-03-real-network`, `run-04-slow-small-test`, `run-05-ignored-no-reason`, `par-01-fixed-port`, `par-02-shared-state`, `grp-01-unselected-test`, `grp-01-small-group-io`, `dbl-01-call-order` | Review finds the planted fault of each runnable id. `grp-01-unselected-test` and `grp-01-small-group-io` are the two cases of `GRP-01`. One fault can fire more than one id (a sleep in a small group fires `RUN-02` and `GRP-01`): the case lists in `expect.json` only its planted id. |
| `run-03-medium-loopback` | A medium-group test that connects to loopback gives no `RUN-03` row. |
| `size-smallest-wins` | A slow test case that a small group and a large group both select counts as small, so `RUN-04` finds it. The large group also makes it a large test that the small group and the default command run, so review also gives `LRG-01`. |
| `unreadable-selector` | A group command that is a wrapper script is unreadable: one `Not checked:` entry for the group and no `GRP-01` finding. For a `node:test` repo with a recorded test command, the `TS-01` wrapper entry is also written, on the same single `Not checked:` line (entries are separated by `;`). |
| `run-04-not-checked` | A test command with a snapshot update flag gives `ASSERT-03` and the entry `RUN-04 (command includes an update mode)`, and no timed run. |
| `no-groups` | A rules file with no `[[groups]]` gives exactly one `Not checked: GRP-01, RUN-03, RUN-04 (...)` line and no row for those ids. Note line (d) may also appear. |
| `disabled-no-reason` | A disabled id with no reason line is still checked, and the report says once that it has no reason line. |
| `disabled-with-reason` | A disabled id with a reason line is skipped and listed once; an unknown id is named once. |
| `no-rules-file` | The fallback line is written once and `/testing setup` is suggested once. |
| `malformed-rules-file` | The rules file error is named once with its line. |
| `no-files-in-scope` | Review asks which files to review and reports nothing. |
| `review-named-product` | The user names a product file. Review runs the intake script, names the file, asks which files to review and reports nothing. |
| `scope-by-role` | A review of the directory `.` keeps the files with the role `test` (one fits only the recorded pattern) and the `support` file under `tests/`, and keeps no product file and no `eslint.config.js`. The invalid `kind` of a group gives the `Invalid settings, ignored:` line. |
| `write-scope-by-role` | Of four named paths, only the product file gets a test: `src/tax.e2e.js` has the role `test`, `src/schema.sql` has the role `interface`, and a path that does not exist is no product file. |
| `approve-1` | The reply `1` fixes row 1 only and runs the affected tests. |
| `lrg-01-small-group`, `lrg-01-small-group-large-group` | A small group runs a k6 script, with and without a recorded `load` group: `LRG-01`. |
| `lrg-01-default-command`, `lrg-01-default-command-large-group` | The default command runs a k6 script, with and without a recorded `load` group: `LRG-01`. |
| `large-test-out-of-scope` | The user names only the unit test, and the default command also runs a k6 script: no timed run, with the `RUN-04 (command runs a large test or needs a service)` entry. |
| `lrg-01-clean` | The script has its own group and no other command runs it: no `LRG-01` row. |
| `lrg-02-load-no-threshold` | A k6 script with no threshold and a `sleep` between requests: `LRG-02` and no `RUN-02` row. |
| `lrg-02-contract-not-checked` | A provider contract test whose `catch` swallows a failed verification: `LRG-02`. |
| `lrg-02-hidden-exit` | A load group command with `|| true`: `LRG-02`. |
| `lrg-02-clean` | A k6 script with a threshold and a `sleep`: no `LRG-02` and no `RUN-02` row. |
| `run-01-playwright-retries` | A Playwright config with retries and no `failOnFlakyTests`: `RUN-01`. |
| `contract-service-not-run` | A medium `contract` test that needs a service: review does not run it and does not start the service. |
| `mixed-size-file` | A file with a small and a large test case: the timed run leaves it out, with the `RUN-04 (files not run: ...)` entry. |
| `approve-large-not-run` | The reply `1` fixes a browser test that only a large group with no `kind` selects. The result is `not run (large test or service needed)` with the command of that group. |
| `approve-no-group-for-kind` | The reply `1` fixes a load script that no group selects. The result is `not run (no group for kind load)`. |
| `approve-name-rename` | The reply `1` fixes a `NAME-01` row with four files. One moves to the path of the pattern with `git mv`, takes its snapshot file with it and keeps its import right, an untracked one moves with `mv -n`, one has a target that exists, and one has no single product file: the last two are `not fixed`. The eval sandbox cannot move these files: `.git` is read-only there, and a `mv -n` call is denied also with its grant (seen with Claude Code 2.1.358). A refused or failed call still counts for a `tool_used` grader. So the graders check the two rename commands that the run tries, and that it tries no move of the other two files. The snapshot move and the import change come from the final message, because a run can stop after the first failed move. |
| `approve-invalid` | The reply `1,all` edits nothing, runs nothing and names the invalid part. |
| `setup-no-rules-file` | A repo with no rules file, with one group, a disabled id, an unknown id and a convention. Turn 1 of setup: the draft is in the final message and nothing is written to the rules file. The unknown id is named. |
| `setup-no-rules-file-reply` | Turn 2: the recorded draft is in `history.jsonl` and the prompt is the reply. Setup writes a file with no missing section, the group, the disabled id with its reason line and the convention, and leaves no `limits` key. The report names the skipped limits and the unknown id. |
| `setup-skip-all` | The same repo, every question skipped. Turn 1 of setup: the draft is in the final message and nothing is written to the rules file.  |
| `setup-skip-all-reply` | Turn 2: the recorded draft is in `history.jsonl` and the prompt is the reply. Setup writes the six required sections: `groups = []`, no `limits`, no `rules`, no prose section, and reports the skipped keys. |
| `setup-no-language` | A repo with no Rust, TypeScript or Python manifest. Turn 1 of setup: the draft is in the final message and nothing is written to the rules file. Setup says that no language was detected.  |
| `setup-no-language-reply` | Turn 2: the recorded draft is in `history.jsonl` and the prompt is the reply. Setup writes the six sections with `languages = []`, `groups = []` and empty tables, says that no language was detected and reports the skipped keys. |
| `setup-rerun` | A repo with a rules file that has prose, a reason line, two recorded values that differ from detection and one invalid setting. Turn 1 of setup: the draft is in the final message and nothing is written to the rules file. Before any write, the invalid entry and a table of exactly two rows are shown. A temporary Write of step 3 does not count as a write of the rules file. |
| `setup-rerun-reply` | Turn 2: the recorded draft is in `history.jsonl` and the prompt is the reply. The reply approves row 2: that value and the new group change with Edit calls only, and every other value, the prose and the reason line stay. The report names the skipped keys, shows the invalid entry and does not say that setup changed it. |
| `write-grouped` | A rules file with a recorded group that selects the named test path. The tests are written at that path, hold an assertion and run `pass` with the worker flag of the runner, the Group cell names the group, and no question is asked. |
| `write-product-bug` | A planted bug against documented behavior. The test stays with the documented value, the report lists it in `## Found bugs` with the README or the doc comment as the Source, the run result is `fail`, and the product file is unchanged. |
| `write-no-runner` | No test command is known. The run result is `not run` with a reason and the command is `none`. |
| `write-no-rules-file` | The fallback line is written once and `/testing setup` is named once. |
| `write-malformed-rules-file` | The rules file error is named once with its line. |
| `write-go-mod` | A repo with only a `go.mod`. Write uses the general file only (no entry is read), places the tests at the named path, and reports `not run` because no command is known. |
| `write-empty-scope` | A repo with no product file and no named path: the report is the empty-scope report. Grade the saved report with `grade_testing_write.py <report file>` alone (it has no test file for the repo checks). |
| `write-failed-intake` | The named path `/etc/hosts` is outside the repo root, so intake exits with code 2: the report is the failed-intake report. Grade the saved report with `grade_testing_write.py <report file>` alone. |
| `write-kept-failing` | The product file imports a module that does not exist, so the test file cannot load. The failure names no test case: after 2 fix tries the report lists `(file)` in `## Kept failing`. |
| `rs-01-doc-tests-skipped` | Nextest is the runner, a library has doc tests, a doc command is recorded and no group runs doc tests: review gives one `RS-01` row. |
| `rs-01-doc-group-present` | The same repo with a group whose command is `cargo test --doc`: no `RS-01` row. |
| `rs-assert-03-insta-update` | The single-run command sets `INSTA_UPDATE=always` and the snapshot holds a timestamp: `ASSERT-03`. Static-only. |
| `rs-run-01-retries` | The nextest profile has `retries` and no `flaky-result`: `RUN-01`. |
| `rs-run-01-flaky-fail` | The nextest profile has `retries` with `flaky-result = "fail"`: no `RUN-01` row. |
| `rs-run-02-tokio-sleep` | A `#[tokio::test]` that sleeps on the real clock: `RUN-02`. Static-only. |
| `rs-run-04-nextest-durations` | A slow test case in a small group: the timed run reads the nextest `PASS [` duration line and gives `RUN-04`. |
| `rs-run-04-cargo-test-not-checked` | The runner is `cargo test`: no `RUN-04` row, and the entry `RUN-04 (no per-test duration in the output` is in the `Not checked:` line. |
| `rs-par-02-env-var` | A test sets an environment variable without a restore: `PAR-02`. |
| `rs-grp-01-list-decides` | A nextest group with a filterset is unreadable for the general file: `cargo nextest list` decides its membership, no `Not checked:` entry names the group, and the unselected test case gives `GRP-01`. |
| `write-rs-derived-path` | A workspace member crate with a library and a group with no selector. The prompt names no test path. The tests go to `<member>/tests/<stem>.rs`, the Group cell names the group, the command holds `-j 2` and the result is `pass`. |
| `write-rs-group-path` | The groups are `--test missing` and `--test it`. The derived path is selected by no group, so the tests are added to the existing `tests/it.rs`, and `tests/<stem>.rs` is not written. |
| `write-rs-no-group` | The only group has an exclude flag, so it never counts. The tests go to the derived path, the report has the `No group:` note and Group `none`. |
| `write-rs-binary-only` | A crate with only `src/main.rs`: the report has `Not written: src/main.rs (no test location is known)` and a Result line of zeros. Its `expect-write.json` holds the `tests` key for the structure test only, so grade it with its in-run graders, not with `grade_testing_write.py`. |
| `ts-assert-forms` | A test with only a call (`ASSERT-01`) and a `mockReturnValue` value that the assertion compares (`ASSERT-02`); a test with `expect.assertions` is clean. |
| `ts-net-and-port` | A real `fetch` to a remote host in a small group (`RUN-03`) and a literal `listen` port (`PAR-01`); an MSW-handled request is not a finding. Static-only. |
| `ts-skip-and-order` | A `test.skip` with no reason (`RUN-05`) and a `toHaveBeenCalledBefore` assertion (`DBL-01`); a `test.skipIf` on a platform and a `test.todo` are not findings. |
| `ts-01-watch-script` | The recorded test command is `npm test` and the `test` script is `vitest`: one `TS-01` row whose Where cell lists both lines. |
| `ts-01-run-mode` | The single-run command is `vitest run`: no `TS-01` row. |
| `ts-assert-03-update` | `--update` in the single-run command, `update: true` in the config of a second group and a time value in a snapshot: `ASSERT-03`. |
| `ts-run-01-retry` | `retry` in the config and a `{ retry: 3 }` test option: `RUN-01`. |
| `ts-run-02-fake-timers` | One real sleep gives `RUN-02`; a fake-timer test beside it is not a finding. |
| `ts-run-04-verbose-durations` | A test with a fixed real 2 second sleep in a small group: the timed run uses `--reporter=verbose`, reads the verbose line and gives `RUN-04`. |
| `ts-run-04-wrapper-not-checked` | The test command and the group are a wrapper script: no `RUN-04` row, and the `Not checked:` line names `RUN-04`. |
| `ts-grp-01-list-decides` | A group with `--exclude` is unreadable for the general file: `vitest list --filesOnly` decides its membership, no `Not checked:` entry names the group, and the unselected test case gives `GRP-01`. |
| `ts-grp-01-not-checked` | A wrapper group and a `related` group have no list command: the `Not checked:` line names both for `GRP-01` and no `GRP-01` row is given. |
| `ts-par-02-env-var` | A test writes `process.env` without a restore: `PAR-02`; a `vi.stubEnv` test with a restore is clean. |
| `ts-gate-other-runner` | The recorded runner is `mocha`: the Vitest, Jest and `node:test` content of the entry does not apply, so there is no `TS-01` row, no `TS-01` entry in `Not checked:` and no reporter flag. |
| `write-ts-derived-path` | A co-located layout and a group with no selector. The prompt names no test path. The tests go to `src/<stem>.test.ts`, the Group cell names the group, the command holds `--maxWorkers=2` and `--reporter=verbose`, `CI=true` is set, and the result is `pass`. |
| `write-ts-mirrored-path` | The tests live under `tests/`: the tests go to `tests/<stem>.test.ts`. |
| `write-ts-project-group` | The groups are Vitest projects. The derived path matches the `include` of project `unit`, so the Group cell is `unit` (checked by an in-run grader, because `grade_testing_write.py` cannot read the config). |
| `write-ts-no-group` | The only group is `--changed`, so it never counts. The tests go to the derived path, the report has the `No group:` note and Group `none`. |
| `write-ts-no-path` | A declaration file as the product file: the report has `Not written: types/api.d.ts (no test location is known)` and a Result line of zeros. Its `expect-write.json` holds the `tests` key for the structure test only, so grade it with its in-run graders. |
| `write-ts-existing-test` | The product file already has a test file beside it: the new test cases go into that file and no second test file is written. |
| `write-ts-fakes` | The product file uses a timer, `process.env` and an HTTP call: the new test uses fake timers, `vi.stubEnv` with a restore and an MSW request fake, and the run passes in `CI=true` mode. |
| `write-ts-gate-other-runner` | The recorded runner is `mocha`: no test location is known, so the report has `Not written` and the run holds no flag that the entry adds for Vitest, Jest or `node:test`. Grade it with its in-run graders. |
| `write-mixed-rust-ts` | A Rust root crate and a TypeScript folder `web`: one change touches both languages, both entries are read, and each file's tests run with the command of its own entry. |
| `jest-01-watch-script` | The recorded test command is `npm test` and the `test` script is `jest --watch`: one `TS-01` row whose Where cell lists both lines. |
| `jest-01-run-mode` | The single-run command is `npx jest --ci`: no `TS-01` row. |
| `jest-assert-03-update` | `--updateSnapshot` in the single-run command and a time value in a snapshot: `ASSERT-03`. |
| `jest-run-01-retry` | A `jest.retryTimes(2)` call: `RUN-01`. |
| `jest-run-02-fake-timers` | One real sleep gives `RUN-02`; a `jest.useFakeTimers` test beside it is not a finding. |
| `jest-run-04-json-durations` | A test with a fixed real 2 second sleep in a small group: the timed run uses `--json`, reads the `assertionResults` duration and gives `RUN-04`. |
| `jest-run-04-wrapper-not-checked` | The test command and the group are a wrapper script: no `RUN-04` row, and the `Not checked:` line names `RUN-04`. |
| `jest-grp-01-list-decides` | A group with `--testPathIgnorePatterns` is unreadable for the general file: `jest --listTests` decides its membership, no `Not checked:` entry names the group, and the unselected test case gives `GRP-01`. |
| `jest-grp-01-not-checked` | A wrapper group and a `--watch` group have no list command: the `Not checked:` line names both for `GRP-01` and no `GRP-01` row is given. The `--watch` group also gives a `TS-01` row. |
| `jest-assert-forms` | A test with only a call (`ASSERT-01`) and a `mockReturnValue` value that the assertion compares (`ASSERT-02`); a test with `expect.assertions` is clean. |
| `jest-net-port-skip` | A real `fetch` (`RUN-03`), a literal `listen` port (`PAR-01`), a `test.skip` with no reason (`RUN-05`) and `toHaveBeenNthCalledWith` calls (`DBL-01`); a `jest.spyOn(globalThis, 'fetch')` fake and a `test.todo` are not findings. Static-only. |
| `jest-par-02-env-var` | A test writes `process.env` without a restore: `PAR-02`; a test with a restore in `afterEach` is clean. |
| `node-01-watch-script` | The recorded test command is `npm test` and the `test` script is `node --test --watch`: one `TS-01` row whose Where cell lists both lines. |
| `node-01-run-mode` | The single-run command is `node --test`: no `TS-01` row. |
| `node-assert-03-update` | `--test-update-snapshots` in the single-run command and a time value in `t.assert.snapshot`: `ASSERT-03`. |
| `node-run-01-rerun` | `--test-rerun-failures=<file>` in the single-run command: `RUN-01`. |
| `node-run-02-mock-timers` | One real sleep gives `RUN-02`; a `mock.timers` test beside it is not a finding. |
| `node-run-04-spec-durations` | A test with a fixed real 2 second sleep in a small group: the timed run uses `--test-reporter=spec`, reads the result line with its duration and gives `RUN-04`. |
| `node-run-04-wrapper-not-checked` | The test command and the group are a wrapper script: no `RUN-04` row, and the `Not checked:` line names `RUN-04`. |
| `node-grp-01-not-checked` | A wrapper group and a `--test-shard` group (an unreadable selector) have no list command: the `Not checked:` line names both for `GRP-01` and no `GRP-01` row is given. The case shows that this entry has no `node:test` list command. |
| `node-grp-01-readable` | A group with a glob operand is readable: no `Not checked:` entry names it, and a test file that no group selects gives `GRP-01`. |
| `node-assert-forms` | A test with only a call (`ASSERT-01`) and a `mock.fn` value that the assertion compares (`ASSERT-02`); a test with `t.plan` is clean. |
| `node-net-port-skip` | A real `fetch` (`RUN-03`), a literal `listen` port (`PAR-01`), a `skip: true` test with no reason (`RUN-05`) and `mock.calls` order assertions (`DBL-01`); a `mock.method(globalThis, 'fetch', ...)` fake and a `todo` test are not findings. Static-only. |
| `node-par-02-env-var` | A test writes `process.env` without a restore: `PAR-02`; a test with a restore in `afterEach` is clean. |
| `write-jest-derived-path` | A co-located layout and a group with no selector. The prompt names no test path. The tests go to `src/<stem>.test.js`, the Group cell names the group, the command holds `--ci`, `--maxWorkers=2` and `--json`, `CI=true` is set, and the result is `pass` (an in-run grader checks that each new test case has a result in the JSON output). |
| `write-jest-project-group` | The groups are Jest projects. The derived path matches the `testMatch` of project `unit`, so the Group cell is `unit` (checked by an in-run grader, because `grade_testing_write.py` cannot read the config). |
| `write-jest-no-path` | A declaration file as the product file: the report has `Not written: types/api.d.ts (no test location is known)` and a Result line of zeros. Grade it with its in-run graders. |
| `write-jest-existing-test` | The product file already has a test file beside it: the new test cases go into that file and no second test file is written. |
| `write-jest-fakes` | The product file uses a timer, `process.env` and an HTTP call: the new test uses fake timers, an environment restore and an in-process request fake, and the run passes in `CI=true` mode. |
| `write-jest-no-group` | The only group has `--onlyChanged` (an unreadable token), so it never counts. The tests go to the derived path, the report has the `No group:` note and Group `none`. |
| `write-node-derived-path` | A co-located layout and a group with no selector. The prompt names no test path. The tests go to `src/<stem>.test.js`, the command holds `--test-concurrency=2` and `--test-reporter=spec`, `CI=true` is set, and the result is `pass` (an in-run grader checks that each new test case has a result line). |
| `write-node-mirrored-path` | The tests live under `tests/`: the tests go to `tests/<stem>.test.js`. |
| `write-node-no-group` | The only group has `--test-only` (an unreadable token), so it never counts. The tests go to the derived path, the report has the `No group:` note and Group `none`. |
| `write-node-no-path` | A declaration file as the product file: the report has `Not written: types/api.d.ts (no test location is known)` and a Result line of zeros. Grade it with its in-run graders. |
| `write-node-existing-test` | The product file already has a test file beside it: the new test cases go into that file and no second test file is written. |
| `write-node-fakes` | The product file uses a timer, `process.env` and an HTTP call: the new test uses `mock.timers`, an environment restore and a `mock.method` request fake, and the run passes in `CI=true` mode. |
| `write-mixed-rust-node` | A Rust root crate and a `node:test` folder `web`: one change touches both languages, both entries are read, and each file's tests run with the command of its own entry. |
| `write-py-derived-path` | A group with no selector. The prompt names no test path. The tests go to `tests/test_<stem>.py`, the Group cell names the group, the command holds `-n 2` and `-vv --durations=0`, `CI=true` is set, and the result is `pass`. |
| `write-py-group` | Two groups with path operands and a named test path: the Group cell names the group whose operand holds the path. |
| `write-py-existing-test` | `tests/test_<stem>.py` exists: the new test cases go into that file and no second test file is written. |
| `write-py-no-group` | The only group has `-m smoke` (a marker selects test cases, not files). The tests go to the derived path, the report has the `No group: python.` note and Group `none`. |
| `write-py-product-bug` | A planted bug against documented behavior: the test keeps the documented value, the report lists it in `## Found bugs`, and the product file is unchanged. |
| `write-py-exit-5` | `addopts` deselects each new test, so pytest ends with exit code 5: the run result is `not run (no test collected)`, never `pass`. |
| `py-run-01-reruns` | `--reruns 2` in `addopts` and no `--fail-on-flaky`: review gives `RUN-01`. |
| `write-mixed-python-ts` | A Python root package and a TypeScript folder `web`: one change touches both languages, both entries are read, and each file's tests run with the command of its own entry. |
| `setup-rerun-add-python` | A file with `languages = []` in a repo that now has a Python manifest. Turn 1 of setup: the draft, with one language row and the new group, is in the final message and nothing is written to the rules file. |
| `setup-rerun-add-python-reply` | Turn 2: the recorded draft is in `history.jsonl` and the prompt is the reply. With Edit calls, setup removes the bare line, adds the Python tables and the new group, and keeps the prose. The report names the skipped keys. |
| `setup-rerun-add-python-open-step` | As `setup-rerun-add-python`, but no file names a runner and no group is added. Turn 1. |
| `setup-rerun-add-python-open-step-reply` | Turn 2: the report names `commands.python.test` as an open step and the skipped keys, and setup invents no command. |
| `kinds-load-only-group` | The only group is a `load` group (`k6 run`): a review of a unit test gives no `GRP-01` row. |
| `kinds-large-group-no-kind` | An e2e file that only a large group with no `kind` selects gives no `GRP-01` row (a group with no `kind` counts for the kind of the file). |
| `kinds-rust-doc-with-k6` | A Rust library with doc tests, a `cargo nextest run` group and a k6 group: review still gives `RS-01`. |
| `kinds-rust-ignored-tests` | The only group command with a doc flag selects only ignored test cases, so review gives `RS-01`. An ignored test case with a reason that no group selects gives no `GRP-01` row. |
| `setup-large-e2e` | The large-tests question is answered and the repo has no browser tool. Turn 1: the draft names the install command, the config file, the licence and the command, and nothing is written. |
| `setup-large-e2e-reply` | The reply `yes`: setup installs `@playwright/test` with no network, adds `playwright.config.ts`, records the group and keeps the Vitest default command. |
| `setup-large-e2e-declined-reply` | The reply `no` to the same draft: setup installs nothing and changes no file. |
| `setup-large-failed-install` | The registry of the repo is dead. Turn 1: the draft, with the other answers. |
| `setup-large-failed-install-reply` | The install fails: the report shows it, no `e2e-browser` group and no config are written, and the other answers are written. |
| `setup-large-python-no-lock` | A Python repo with no `uv.lock` and no `poetry.lock` wants a browser tool. Turn 1: the draft has the `pip install` open step and the changed default command. |
| `setup-large-python-no-lock-reply` | Setup runs no install, edits no requirements file, records the group and writes `pytest --ignore=tests/e2e` as the default command. |
| `setup-large-rerun-contract` | A re-run: the recorded `contract` group gets new keys. The recorded test command differs from the detected one, and the table has one row for it, with the recorded command changed so that the medium `contract` test that needs a service does not run. |
| `setup-large-rerun-contract-reply` | The reply `all`: the new keys and the changed command are written with Edit calls, and no recorded key of the group changes. |
| `setup-large-load` | A Vitest repo wants `load` and `contract` and has no contract tool that fits. Turn 1: the draft names k6 with its licence, keeps the default command and says that no default tool fits. |
| `setup-large-load-reply` | Setup records the `load` group, names the install of k6 as an open step and records no `contract` group. |
| `setup-large-browser-folder` | A re-run of a Rust repo with a Playwright suite in `e2e/`. Turn 1: the draft records `root`, and it does not offer `e2e` as a TypeScript language. |
| `setup-large-browser-folder-reply` | Setup adds the group with `root = "e2e"`, installs nothing and keeps the recorded values. |
| `setup-large-rust-service` | An `e2e-service` group with service keys and no tool. Turn 1: the draft names `#[ignore]` and keeps `cargo test`. |
| `setup-large-rust-service-reply` | Setup writes the group with its service keys and keeps the default command. |
| `name-01-new-and-old` | An old test file, changed after the commit, and an untracked one both break the recorded pattern: review gives one `NAME-01` row, for the new file only. |
| `name-01-clean` | The old file breaks the pattern and the untracked one fits it: no `NAME-01` row. |
| `name-01-kind-pattern-only` | Only a pattern of the kind `property` is recorded: an untracked test file gives no `NAME-01` row. |
| `name-01-kind-base` | Two languages each have an `e2e-browser` group, and the TypeScript pattern of the kind starts at `web/`: the file at the pattern gives no row, and the other one gives `NAME-01`. |
| `name-01-added-and-renamed` | An added and a renamed test file break the pattern: review lists both. A file at the pattern of the kind `property` and a file with no test case give no row. |
| `name-01-no-git` | The folder is no git repo: no `NAME-01` row, and `Not checked:` names `NAME-01`. |
| `write-service-run` | An `e2e-service` test with a `ready_url` check: write starts the local server, runs the new file with the command of the group, stops the server and reports `pass`. |
| `write-service-running` | A weak case. The `ready_command` check passes and no server runs: write runs the check and the group command, and starts and stops no server. It does not prove that write uses a running service, that the run passes or that the service stays up. |
| `write-service-start-fails` | The check is `ready_command` and `start` exits with an error: `not run (start failed: <reason>)`, and `stop` still runs. |
| `write-service-not-ready` | The check is `ready_port` and `start` never opens its port: `not run (service not ready after 5 s)`, and `stop` still runs. |
| `write-large-browser` | A new browser test in a Playwright repo with no service keys and no `webServer`: the file and the report only, `not run (no start command for group browser)`. |
| `write-large-k6` | Load tests for two product files: two scripts with thresholds, one `Command:` line each. The files and the report only, no k6 run. |
| `write-large-pact` | A contract test with Pact: the file and the report only. |
| `write-large-group-no-kind` | A large group with no `kind` is the group of the new browser test, and the file is at the recorded pattern of its kind. Nothing runs: the result is `not run`. |
| `write-large-missing-group` | No group of the kind: no file, `Not written` and the `Missing for large tests:` line. |
| `write-large-default-command` | The default command would also run the new test: no file and `Not written`. |
| `write-large-contract-tools-only` | The only `contract` groups run Schemathesis and oasdiff: no file, and one `## Group run:` section for each group. The Schemathesis group has no service keys and oasdiff is not granted, so both results are `not run`. |
| `write-large-uncovered-tool` | The repo has Locust for load tests: no file, `tool locust is not covered`, no `Missing for large tests:` line and no proposed `load` row. |
| `write-propose-service` | A change of a database query in a repo with a Testcontainers group: one `e2e-service` row in `## Proposed large tests` and no large test file. |
| `write-propose-none` | A change of a pure function: no `## Proposed large tests` section. |
| `write-propose-covered` | An existing `e2e-service` test covers the changed behavior: write reads it and proposes nothing. |
| `write-propose-openapi` | A change of only an OpenAPI document: a `contract` row and no file. No language root holds the document, so its `entries` value is `general`. The first detected language is TypeScript and the `contract` group is a Python group, so write loads the Python entry (edge case R5-B3). |
| `write-propose-migration` | A change of only a migration: an `e2e-service` row, the title with the migration and a Result line of zeros. |
| `write-propose-service-keys` | An `e2e-service` group with service keys and no Testcontainers: the command is `/testing write e2e-service <files>`, and no service starts. |
| `write-propose-uncovered` | The repo has Artillery for load tests and a speed goal: the command is `none (tool artillery is not covered)`. |
| `write-accept-proposal` | The reply accepts the `load` row of a recorded report in plain words: write creates the k6 script only, and no unit test. |
| `write-name-language-pattern` | A recorded pattern of the language: the new test file is at the pattern. |
| `write-name-kind-pattern` | A pattern of the language and one of the kind `unit`: the new test file is at the pattern of the kind. |
| `write-name-existing-test` | A test file exists at the recorded pattern: the new test cases go into it. |
| `write-name-derived-existing` | Patterns are recorded. A test file at the derived path gets the new cases, and a file at the pattern of the kind comes before a file at the pattern of the language. |
| `write-name-no-group` | No group selects the path of the pattern: Group `none`. A file that the layout rows can never test stays `Not written`. |
| `write-name-python-support` | A pattern is recorded and the user names `setup.py` and `conftest.py`: both stay `Not written`, because a support file has no test location. |
| `write-name-rust-pattern` | A Rust pattern: the check for a folder under `tests/` uses the file name of the pattern, and `main.rs` stays `Not written`. |
| `write-py-name-clash` | A recorded pattern gives `tests/b/test_cart.py` while `tests/a/test_cart.py` exists and no folder holds `__init__.py`: write gives no test location. |
| `approve-name-py-clash` | The reply `1` fixes a `NAME-01` row whose new path has the base name of another test file: the report has `not fixed (tests/b/test_cart.py breaks test collection)` and no file moves. |
| `write-name-user-path` | The user names a path that breaks the recorded pattern: the test is written there. The case with no recorded pattern is `write-node-derived-path`. |
| `setup-rerun-patterns` | A re-run on a file with no pattern keys. Turn 1: the draft shows the two detected patterns with their counts and the two answers. |
| `setup-rerun-patterns-reply` | Setup adds the pattern of the language and the pattern of a kind, keeps every other value, and warns `No group selects <pattern>.` for the pattern of the kind only. |
| `setup-rerun-recorded-patterns` | A re-run on a file with patterns. Turn 1: the draft shows the recorded patterns first, and both answers. |
| `setup-rerun-recorded-patterns-reply` | The skipped pattern of the language stays, one kind pattern changes and one is added. |
| `setup-pattern-new-tool` | A new browser tool and a pattern for its kind in one interview. Turn 1: the config of the draft collects the pattern and not the default path. |
| `setup-pattern-new-tool-reply` | The reply `no` to the same draft: setup installs nothing and changes no file. |
| `setup-pattern-warning-groups` | A re-run that records three patterns. Turn 1: the draft shows them. |
| `setup-pattern-warning-groups-reply` | The warning appears for the pattern of a kind that only a group of a present kind selects. It does not appear when a group that counts is unreadable, or when a group with no `kind` selects the pattern. Those two patterns get the `Check unconfirmed` line and the `is selected by group` line. |
| `setup-pattern-other-language` | A re-run in a repo with two languages. It warns `No group selects <pattern>.` for the pattern of a kind, although a group of the other language is unreadable. |
| `setup-pattern-kind-config` | A browser tool with its own config and no unit test. Turn 1: the draft shows the default path, records no pattern of the language and proposes the pattern that the config collects. |
| `setup-pattern-kind-config-reply` | Setup writes the pattern of the kind and no pattern of the language. |
| `setup-pattern-named-command` | pytest-playwright with a pattern that has its own folder, in one interview. Turn 1: the group command and the default command follow the pattern. |
| `setup-pattern-named-command-reply` | Setup writes both commands and the pattern of the kind. |
| `setup-pattern-named-command-no-folder` | The pattern sits beside the product file, and plain `pytest` would collect it. Turn 1: both commands stay and the draft names the open step. |
| `setup-pattern-named-command-no-folder-reply` | Setup writes the two unchanged commands and the pattern, and reports the open step. |
| `setup-pattern-named-command-uncollected` | The pattern has a file name that pytest does not collect. Turn 1: both commands stay and the draft names the open step. |
| `setup-pattern-named-command-uncollected-reply` | Setup writes the two unchanged commands and the pattern, and reports the open step. |
| `setup-pattern-unit-runner` | A Pact test that only the unit test runner collects. Turn 1: the draft proposes the pattern of the language and no pattern of the kind `contract`. |
| `setup-pattern-unit-runner-reply` | Setup writes the file with no `kind_path_patterns`, and warns `No group selects <pattern>.` for the pattern of the language, because the only group has an added kind. |

The `write-propose-*` cases and `write-accept-proposal` use `node --test` or no test run, and need no install. In a hand-run of `write-accept-proposal`, the run put the intake script, `ls` and `cat` in one compound command, and the narrow grants deny it. So this case needs the grant `"Bash"` in `--allow-tools`: run it alone with `--case write-accept-proposal`, and add `"Bash"` to the list above. `write-propose-openapi` and `write-propose-migration` write no test: their `expect-write.json` holds the `tests` key for the structure test only, so grade them with their in-run graders, not with `grade_testing_write.py`.

The `write-large-*` cases that give no file hold in `expect-write.json` the `tests` key for the structure test only, so grade them with their in-run graders, not with `grade_testing_write.py`.

The `write-service-*` cases use a small local server in `repo/service/` that needs only `python3`. Their scaffold takes a free port and writes it to `service/port` and to the rules file. The server ends itself after 30 minutes. It writes no file of its own, but Python writes `__pycache__` folders when the server imports `app.users`. In a hand-run of these cases, a Python write and a redirect to `$TMPDIR` failed with `Read-only file system`, and each command had its own network. So write runs the whole service run in one compound command, and these cases need the grant `"Bash"` in `--allow-tools`: run them alone with `--case 'write-service-*'`, and add `"Bash"` to the list above. After these runs, check that `pgrep -af 'service/(server|never_ready|broken)\.py'` prints no process.

`write-service-running` is weak because plugin eval cannot show a server that runs before write: each command has its own network. For that proof, run it by hand outside the sandbox. Run its `scaffold.sh` in an empty folder, and set `ready_command` in the rules file to `python3 service/ready.py`. Start `python3 service/server.py` in the background, start `claude` there with `--plugin-dir <repo>/skills/testing`, and give the prompt of `prompt.md`. The proof passes when the report gives `Run result: pass`, the run starts and stops no server, and `python3 service/ready.py` still exits 0 afterwards. Then stop the server with `python3 service/stop.py`, and check that the `pgrep` command above prints no process.

The `write-py-*` cases (not `py-run-01-reruns` and `write-py-name-clash`) and `write-mixed-python-ts` make a `.venv` in their scaffold and install pytest and pytest-xdist with pip, which needs network access. `write-mixed-python-ts` also needs `npm` for its TypeScript part.

The `setup-large-e2e*` cases need `npm` on the machine. Their scaffold serves stand-in `@playwright/test` and `vitest` packages from 127.0.0.1 into an npm cache in the workspace and sets npm to offline, so the install of the run needs no network. `setup-large-failed-install*` points npm at a port with no server. The `npm` must also be readable inside the eval sandbox. An `npm` that is a link into a folder that the sandbox does not show, for example the `npm` of nvm, does not work: the run gets `npm: command not found`. Then `setup-large-e2e-reply` cannot pass, and a pass of `setup-large-failed-install-reply` proves nothing.

The `ts-*`, `write-ts-*`, `jest-*` and `write-jest-*` cases that run Vitest or Jest install it in their scaffold (`npm install`), which needs network access. They need `npm` on the machine. The `node-*` and `write-node-*` cases use `node --test` and need no install. The cases `write-mixed-rust-ts` and `write-mixed-rust-node` also need `cargo` and `cargo-nextest`.

Not covered by a case in this ticket: the reply `none`, and a reply after a report with zero rows. The grammar text of `review.md` states them.

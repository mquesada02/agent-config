# Write module

`/testing write` writes runnable tests for a change, runs them and reports. Run the steps in this order. Never skip a step and never reorder them. Write never asks the user a question and never waits for a plan approval. Every input state maps to one defined path, and every product file that gets no test is named in the report with its reason (see "Report contract"). The one exception is the tool-only `contract` run of "No tool, no group": its report names the files in the title only.

Write creates a test of an added kind (`e2e-browser`, `e2e-service`, `contract` or `load`, [general.md](general.md)) only when the user names the kind. Then "Tests of an added kind" applies to these tests, and it wins over a step below that says something else. A run with no named kind only proposes such a test ("Proposals").

The flow in [SKILL.md](SKILL.md) has already found the product files and the interface files ("Interface files") and run the intake script. Its output is the input of this module. The general file ([general.md](general.md)) is loaded.

Write edits no product file. It adds test cases, and in an existing test file it adds only test cases, helpers and import lines and changes no existing test case.

## Step 1: Settings

Take each setting from `rules.settings`. A missing section (see `rules.missing_sections`), an absent optional key or a set `rules.error` falls back to `detected.facts` for this run. Write ignores `rules.disabled`: an id that review skips is still followed by write.

## Step 2: Choose

For each product file, in the order of the files:

1. Pick the test points from `## Test points` of [general.md](general.md).
2. Pick the kind from `## Kinds of tests` of [general.md](general.md). When the user names an added kind, the kind is that kind.
3. Pick the size and the group as "Group and size" says.
4. When a loaded entry exists for the language, use its how-to for each rule.
5. Give each test case a one-line reason.
6. Give each expected value of an assertion a source (see "Criterion for test wrong or product wrong"). A test case with no source for its expected value is not written.

A product file gets no test, and is reported as not written, when no test location is known for it (see "Test location"), when it has no test point, or when no test point has a test case with a source. The reason is the first of these that applies: `no test location is known`, `no test point`, `no test case has a source for its expected value`.

## Step 3: Write

Put each test case at its test location (see "Test location"), under the rule at the top of this file. Write a stored snapshot by hand from the source of the expected value, never from a run output. Never use an update mode.

## Step 4: Self-check

Read each new test case against the checked rule text of [general.md](general.md): `## Rules`, `## Sizes and groups`, `## Doubles and seams`, `## Parallel safety` and `## Flakiness`, check each new test file against the patterns of `NAME-01`, and check each new test of an added kind against `LRG-02`. Change the test case until none of those rules would flag it. The sections `## Kinds of tests`, `## Test points` and `## Design topics` are followed while you write, not flagged. The exceptions are `GRP-01` in the no-group states of "Group and size", `GRP-01` for a test location that no readable group selects, `NAME-01` for a path that the user names (write keeps that path, and review can report it), and `RS-01`, `TS-01` and `LRG-01` (repository settings, not test-case rules: write does not change the repo command).

## Step 5: Run

Run the new test files. Step 6 may run again, with the same rules.

- The command is the `commands.<language>.test` setting, else the detected fact.
- Build it as steps 2 to 4 of "Timed run" in [review.md](review.md) say, with the files that write wrote to as the in-scope test files to narrow to: set 2 workers with the worker flag, use no watch command and no update mode.
- Set the environment variable `CI=true` and stop a run that lasts more than 10 minutes, as step 5 of "Timed run" says. Write does not run `git status`, because it writes files on purpose.
- The run is one per language. A file of an added kind is not part of it: it runs as "Tests of an added kind" says. The result of each file follows "Run result rule", so it is never `pass` for tests that did not run.
- The run result of a file is that of the last run that completed. When a re-run cannot complete, the fix loop ends and the Reason of the test case says so.

## Step 6: Fix

Classify each failing new test case once per failure by "Criterion for test wrong or product wrong".

- A failure that names no test case (a compile, parse or collection error) counts as one failure of its test file. It is a "test wrong" case. A file that still fails after 2 tries is kept failing, with `(file)` in the Test column and its path in the File column.
- A failing existing test case is not classified and not fixed. It makes the run result `fail` and is listed in it.
- Test wrong: fix the test case and run again. Make at most 2 fix tries in all for that test case. A test case that still fails after 2 tries stays, and the report lists it as kept failing.
- Product wrong: keep the test case, make no fix try, and report it as a found bug.

## Step 7: Report

Decide the proposals as "Proposals" says. Then write the report as your final message, as "Report contract" says.

## Run result rule

Every run state maps to one result. The result of a test file is the first of these that applies:

1. `not run (<reason>)`: no command is known, or the command cannot start, is a watch command (a watch flag, a watch subcommand, or a form that a loaded entry names as a watch form: for Vitest, the bare form, the `related` form without `--run` and every watch marker of its `TS-01` table; for Jest, `--watch` and `--watchAll`; for `node:test`, `--watch` and `--watch-path`), has an update mode, or runs more than 10 minutes.
2. `fail (<names>)`: a test case of the file failed. A failure that names no test case is named by the path of the test file that holds it. Also `fail`: the run has a failure or a non-zero exit that no reported file holds. Then every file of the language gets `fail (<name or exit code>)`. An exit code that a loaded entry names as an empty run (pytest and `unittest`: 5) is no failure: it gives result 3.
3. `not run (no test collected)`: the run completed with no failure for the file, but a new test case of the file is not shown as executed.
4. `pass`.

A test case is shown as executed when the output names it, or when the output gives an executed count (for its file, else for the whole run) that is at least the number of new test cases. Write adds no reporter flag, except two: the Playwright argument `--reporter=list` of [large.md](large.md), and else the reporter argument that a loaded entry names (Vitest: `--reporter=verbose`, Jest: `--json`, `node:test`: `--test-reporter=spec`, pytest: `-vv --durations=0`, `unittest`: `-v`), which shows each test case as run.

## Group and size

The size of a test case is what "Size and group of a test case" in [general.md](general.md) gives: the smallest size among the readable groups that select its file. Write cannot move the file: the test location is the one that "Test location" gives. An unreadable group never counts. A group that selects only by a name filter selects test cases, not files.

- A readable group selects the test location: the wanted size is the size of that group (the smallest, when several select it). Write writes the test cases to fit it, with the double rule of `## Kinds of tests` in [general.md](general.md), so that review gives no `GRP-01` for them. The Reason cell says `size of group <name>`.
- No readable group selects it: the wanted size comes from `## Kinds of tests` in [general.md](general.md), and the Reason cell says why the Group is `none`. Review can report `GRP-01` there. That is a defined exception: review can report `GRP-01` for a written test case there. It holds when the language has no group, every group is unreadable, the rules file is missing or malformed, or the test location is outside every group. Review checks no `GRP-01` where [general.md](general.md) says it is not checked.
- The Group and Size cells hold what review's sizing gives for the file as written: the smallest-size readable group that selects it, else Group `none` and the wanted size.
- Write never writes a test case that needs more than medium. A large group size is only the Size cell value that review gives. The one exception is a test of an added kind that the user accepted by naming the kind ("Tests of an added kind").

## Libraries and conventions

Follow the `libraries` and `layout.setup_files` settings of the language (property, snapshot, fakes, async, setup files). Skip a kind of test when its library is missing, or when its commit rule is `false` (`commit_snapshots` for snapshot, `commit_regressions` for property). Then take the next kind that fits, in the order of `## Kinds of tests`.

- A library fact is missing when its value is null or empty, whatever its status. A list `[]` means none.
- A commit rule that is null does not skip the kind. Only `false` does. So a TypeScript property test is allowed.
- Unit and integration need no library.

## Test location

A test location is the path of a separate test file, relative to the repo root. A product file has one test location for each kind of its test cases: two kinds with different patterns give two files. The first of these items that applies gives the location.

- **(a) Named path.** The user names a path. The test location is that path, for the product file that it is paired with. It is never replaced, also when it breaks a recorded pattern; the group is only reported.
  - With one product file in scope, the named path belongs to that file.
  - With several product files, a named test path belongs to the product file whose stem its file name starts with, when exactly one product file matches. Else it belongs to none and is ignored.
- **(b) Existing test file.** The product file already has a test file for the same kind. For the four present kinds, this item looks for it only when a pattern of the kind or of the language is recorded. It is first the file at the recorded pattern of the kind, then the file at the recorded pattern of the language. When neither file exists, it is found as the loaded entry finds it (a file at a derived path, or an existing test file of its location table). With no such recorded pattern, the states of (g) decide, the group path included. For an added kind, it is the file at the path that (d) or (e) gives. Write adds its test cases there.
- **(c) Product file that no separate file can test.** There is no test location (reason `no test location is known`). The loaded entry holds the cases: for Rust, each case in which "Path derivation" derives no path; for TypeScript, row 1 of the location table of the runner; for Python, a file with the role `support`. In Rust, the check for an existing folder `tests/<name>/` uses the file name that (d), (e) or (f) gives. The other rows of the location tables describe the layout and not the product file, so a recorded pattern comes before them. This item does not apply to `e2e-browser` and `load`, or to a file with the role `interface`.
- **(d) Recorded pattern of the kind.** `layout.<language>.kind_path_patterns.<kind>`.
- **(e) Default path of an added kind.** For an added kind only: its default path ("Default paths" in [general.md](general.md)).
- **(f) Recorded pattern of the language.** `layout.<language>.test_path_pattern`. It never applies to an added kind.
- **(g) No recorded pattern applies.** The first of these states that applies decides:

  2. The loaded entry derives no path for the product file. There is no test location (reason `no test location is known`), whatever the groups say. Language entries derive paths under their `layout` how-to.
  3. The path that a loaded entry derives is selected by a recorded group that applies and is readable (read as if the file existed). The test location is the derived path.
  4. The derived path is selected by no group, and the loaded entry finds a path that a recorded group selects. The test location is that path, and write adds its test cases to that existing file, edits no other file and changes no existing test case.
  5. The derived path is selected by no group, and no group path exists. The test location is the derived path, with Group `none` (see "Group and size").

The placeholders of a pattern are those of "Optional keys" in [SKILL.md](SKILL.md). The path that (d) or (f) gives is used also when no readable group selects it: then the Group is `none` (see "Group and size").

A derived or pattern path belongs to its own product file. When the file already exists, write adds its test cases to it and changes no existing test case. An inline test module in the product file is never a location, because write edits no product file.

## Tests of an added kind

[general.md](general.md) holds the added kinds, their sizes, their default paths and when a group needs a service. [large.md](large.md) holds the tool facts.

### The kind that the user names

The kind is the first argument of `/testing write`, or the added kind that the request names. An argument that is both a kind name and an existing path is the kind. With a named kind, write creates tests of that kind only, for the product files in scope. Without a named kind, write creates no test of an added kind.

The user can also accept a row of the latest report in plain words (for example "yes, add the service test"). That names the kind of the row. Run `/testing write <kind> <files>` with the kind and the files of the row (step 1 of the write flow in [SKILL.md](SKILL.md)), also when the Command cell starts with `/testing setup` or is `none`: then "No tool, no group" gives the reason.

### No tool, no group

A `contract` run with a recorded group of Schemathesis or oasdiff runs that group ("A tool with no test file"). When no other tool and no other group of the kind exists, the run creates no file and gets no `Not written:` line for the reasons below.

Write creates no file when something that the test needs is missing. It adds the line `Not written: <path> (<reason>).` for each file in scope, where the path is the product file or the interface file. In a reason, `<path>` is the path of the test file. The reason is the first of these that applies:

1. `no tool for kind <kind>`: the repo has no tool for the kind.
2. `tool <name> is not covered`: [large.md](large.md) does not cover the tool of the repo (for example Locust, Artillery, thirtyfour or fantoccini).
3. `no group for kind <kind>`: the rules file records no group of the kind for the language of the product file.
4. `no test location is known` ("Test location").
5. `no group of kind <kind> selects <path>`: each group of the kind can be read, and none selects the path.
6. `the tool does not collect <path>`: the config of the tool leaves the path out ("Collects" in [large.md](large.md)).
7. `<name> would also run it`: the test is large by kind, and a command whose selection can be read includes the path. The name is `the default command` or `group <name>` (a small or medium group).
8. `no test point`, else `no test case has a source for its expected value` ("Step 2: Choose").

- **The tool of the kind** is what the commands of the recorded groups of the kind run. When no such command names a tool, it is `detected.large_tools.<kind>`. Reason 1 applies when both are empty. Reason 2 applies when none of them is covered. For `e2e-service`, a recorded group with service keys counts as a covered tool: write uses the test runner of the language and a plain client, with no Testcontainers. Write adds no tool.
- **A group of the kind** is a group of the language of the product file that has this `kind`, or has no `kind` and selects the test path. For `contract`, a group counts only when its size is at least the size of the test: medium when both sides run locally, large when the test calls a remote service. A group that runs Schemathesis or oasdiff runs no test file, so it never counts. It is run as "A tool with no test file" says.
- **A medium `contract` test that calls a provider outside its test process** is left out of the default command too: when the default command would run it, the reason is `the default command would also run it`. In Rust, write creates it with the `#[ignore = "<reason>"]` attribute of a large test ("Ignored tests in Rust" in [large.md](large.md)), so the default command does not run it and this reason does not apply.

With reason 1, 3, 5 or 7, the report also gets the note line `Missing for large tests: <kind>. Run /testing setup.`

### Group

- When several readable groups of the kind select the file, it runs in one: the group with the smallest size, then the first one in the rules file. The `Group` cell holds its name, the `Size` cell its size, and only its service keys are used.
- When no readable group of the kind selects the file and one or more groups of the kind cannot be read, write uses the first of these in the rules file, and runs only its command. The `Group` cell holds its name, the `Size` cell its recorded size, and there is no `No group:` line for the file. The run shows if the command executes the test.

### Test data

Each test makes its own data (`PAR-02`). A seed command is a part of `start`. The tests read the address of the service from the config of the tool or from the environment.

### Command

- A file of an added kind runs with the command of its group, in the `root` of the group (default: the root of its language), narrowed to the files that write wrote to, with 2 workers ("Named files" and "2 workers" in [large.md](large.md)).
- There is one run for each group. A failure that names no test case counts only for the files of that run.
- k6 takes one script, so each script is one run, one after the other, and each file section has its own `Command:` line with its script.
- Set `CI=true` and stop a run that lasts more than 10 minutes. The one exception to `CI=true` is in "Playwright" of [large.md](large.md).
- Write adds the reporter argument that [large.md](large.md) names for Playwright (`--reporter=list`), else the one that the loaded entry names.

### Service run

A group that needs a service ("Services" in [general.md](general.md)), has no service keys and has nothing else that starts the service gives `not run (no start command for group <name>)`.

For a group with service keys, do these steps in this order. Run each command in the `root` of the group.

1. Run the readiness check. When it passes, the service was running: use it, and skip steps 2, 3 and 5. This holds for the whole run, also when a test then cannot connect: write starts no copy of the service, neither for a fix nor for a check.
2. Run `start` in the background, and keep its process id or task id.
3. Repeat the readiness check until it passes, `ready_timeout_s` is over, or `start` exits with an error. An exit of `start` with code 0 is no error.
4. Run the group command, with the 10-minute stop. When the check did not pass, do not run it.
5. Always run `stop`, also after a failed start, a failed run or a stopped run. Then end the `start` process and the processes that it started, when they still run. Never end a process that write did not start.

A readiness check passes when: `ready_url` answers with a status from 200 to 399 (follow no redirect); `ready_port` accepts a TCP connection on `127.0.0.1`; `ready_command` exits with 0.

With several runs for one group (k6 scripts, or a run again after a fix), steps 1 to 3 come once before the first run, and step 5 comes once after the last one.

Write removes only the containers and volumes that its run created. It never runs a prune command.

### Load run

- A write run of k6 is short and local: at most 2 virtual users and at most 10 seconds of load (an iteration in flight can end later), limited to 2 CPU cores by the operating system ("k6" in [large.md](large.md)). When no such limit is available, the result is `not run (no CPU limit available)`.
- Before the run, read the target from the script, its imports and the environment that the group command sets. A target that is not loopback gives `not run (remote target)`, unless the user names that target for this run. A target that write cannot read gives `not run (target unknown)`.
- The first of these that applies gives the result: the target, then `no start command for group <name>`, then the CPU limit. Settle all three before the service run, so write starts no service for a run that it does not make.
- A full load run is for the user to start.

### Result of an added kind

The "Run result rule" applies, with these additions:

- `not run (start failed: <reason>)`: `start` exits with an error, for example because its port is taken.
- `not run (service not ready after <n> s)`: the readiness check does not pass in time. `<n>` is `ready_timeout_s`.
- A `not run` result gets no fix try and no `## Kept failing` row.
- A k6 script is one test case, named by its file name, so its table has one row with the file name in the `Test` cell. It is shown as executed when the summary has at least one iteration. A crossed threshold is a failure of this test case: `fail (<file name>)`. The `Expected` cell of `## Found bugs`, or the `Reason` cell of `## Kept failing`, names the threshold.
- A failed `stop` adds the note line `Stop failed for group <name>: <command> (<exit code or reason>).`, one for each group.

### A tool with no test file

Schemathesis and oasdiff have no test file. `/testing write contract <files>` creates no file for them. It runs each recorded group of the kind `contract` whose command runs one of these tools, whatever the language of the group and of the files. Test files of other `contract` groups are written as usual. Sources for the two tools: [CLI](https://schemathesis.readthedocs.io/en/stable/reference/cli/), [git revisions](https://github.com/oasdiff/oasdiff/blob/main/docs/GIT-REVISION.md).

- Each group run has one section `## Group run: <group name>` with the lines `Command:` and `Run result:`, and no table. It comes directly after the file sections and before `## Found bugs`. Each one counts as one file in the Result line.
- Run the group command in the `root` of the group, with the flag of "2 workers" in [large.md](large.md) when the tool has one, with `CI=true` and the 10-minute stop.
- Before the run of a Schemathesis group, read its target from the group command, the environment that the command sets and the config file of the tool. A target that is not loopback gives `not run (remote target)`, unless the user names that target for this run. A target that write cannot read gives `not run (target unknown)`. These two results come before `no start command for group <name>`. With a loopback target the group needs a service, so "Service run" applies to it.
- The `Run result` is `pass` for exit code 0. It is `not run (no operation tested)` when a Schemathesis run tested no operation, whatever its exit code. It is `fail (exit code <n>)` for any other exit code that is not 0. The exit codes of the tools are in "Schemathesis" and "oasdiff" of [large.md](large.md). The `not run` reasons of "Run result rule" and "Result of an added kind" apply too.
- A failed group run gets no fix try, and no row in `## Found bugs` or `## Kept failing`. It counts in `fail` of the Result line.

## Proposals

Write never creates a test of an added kind on its own, `contract` included. It adds a proposal when it judges that the change needs one ("Proposals" in [general.md](general.md)):

- at most one proposal for each added kind;
- none when an existing test of that kind already covers the changed behavior. Read the tests of the kind before you decide;
- none for the kind that the run names, also when the run creates no file.

A proposal is one row of the section `## Proposed large tests` ("Report contract"). The `Command` cell is `/testing write <kind> <files>`, where `<files>` are the files in scope that need the test, separated by spaces. Load [large.md](large.md) before you fill the cell: it says which tools are covered. The first of these that applies replaces the command:

1. The tool of the kind is not covered: `none (tool <name> is not covered)`.
2. The repo has no tool for the kind, or no recorded group of the kind for the language of the files: `/testing setup, then /testing write <kind> <files>`.

"The tool of the kind" is as "No tool, no group" says, so for `e2e-service` a recorded group with service keys counts as a covered tool. A recorded group of Schemathesis or oasdiff counts as a group of the kind `contract` here, whatever its language and the language of the files.

## Interface files

A file with the role `interface` (an OpenAPI document or a `.sql` file) is no product file. For its proposals, write takes the interface files of the candidate files of step 1 of the write flow in [SKILL.md](SKILL.md): the named paths, else the changed files.

- The language of such a file is the `language` of the first recorded group of the proposed or named kind, else the first detected language. Load the entry of that language (step 4 of the write flow in [SKILL.md](SKILL.md)).
- When the user names or accepts the kind `contract` or `e2e-service`, write treats the file as a product file for that kind. For another named kind it gets the line `Not written: <path> (no test point).` This reason wins over the list of "No tool, no group".
- Its test location follows "Test location" without item (c). For Rust, an interface file outside every crate gives no `<package>`, so it has the reason `no test location is known`.
- With interface files and no product file, write makes no test of a present kind. When it has a proposal or a `Not written:` line, the report has the title with these files, a Result line of zeros, the lines and the proposals. When it has neither, it is the empty-scope report.
- With product files too, the title holds the product files, and each interface file that a `Not written:` line names.

## Criterion for test wrong or product wrong

Before a fix, name the source of the expected value of the failing assertion: a spec or ticket line, documentation, a doc comment, a type or interface contract, or the words of the user. The source must exist before the run. An observed value of the code under test is never a source. Then:

- The product code is wrong when the test code itself is sound (it compiles or parses, and its imports, fixtures and setup work) and the call under test breaks what the source says. That is a failed assertion, or an error, panic or crash inside the product code. A build failure names no test case, so it is a "test wrong" case.
- The test is wrong in every other case: the failure is in the test code (a compile or parse error, a missing import or fixture, a wrong setup, a flaky or timing result with no failed assertion), the expected value has no source, or the source does not support the expected value.

A run that hits the 10-minute stop is not classified: its result is `not run`.

A fix try changes the test mechanics, or changes an expected value only to a value that its source supports. It never changes an expected value to the observed output without a supporting source. Report a found bug with its source.

## Report contract

The report is your final message. It has these parts, in this order.

1. The title `# testing write: <scope>`. The scope is the product files ("Interface files" says when it holds interface files), joined with a comma and a space. It is `none` for an empty scope and for a failed intake.
2. The line `**Result: N files, N pass, N fail, N not run, N bugs.**` The counts are test files and group runs by run result, and found bugs. An empty scope and a failed intake have all zeros.
3. The note lines, each at most once, in this order. The empty-scope report has only the line `No product file in scope. Name the files to test.` The failed-intake report has only the line `Intake failed: <message>.` Neither has a file section or another note. Otherwise:
   - The fallback line, with the same text and conditions as note line (d) in [review.md](review.md). It is the only line that holds `/testing setup`, with two exceptions: the `Missing for large tests:` line and the `Command` cells of the proposals.
   - The line `Invalid settings, ignored: <path> (<message>)[; ...].` Write it only when `rules.invalid_settings` is not empty. Each entry is one `path` and its `message`.
   - The line `No group: <languages>. Tests are placed at the named, pattern or derived path.` The languages are each entry value (`rust`, `typescript`, `python` or `general`) that has a test case with Group `none`.
   - One line `Not written: <path> (<reason>).` for each product file that gets no test, in the order of the files (the exception is the tool-only `contract` run of "No tool, no group"). A report whose every product file is not written has no file section and, with no group run, a Result line of zeros.
   - The line `Missing for large tests: <kind>. Run /testing setup.`, as "No tool, no group" says.
   - One line `Stop failed for group <name>: <command> (<exit code or reason>).` for each group whose `stop` failed. These are the last note lines.
4. One section per test file, `## File: <path>`, in the order of the files. It holds the table with the header `| Test | Point | Kind | Size | Group | Reason |`, then the line `Command: ...`, then the line `Run result: ...`.
   - One table row for each new test case. `Kind` is `unit`, `integration`, `property`, `snapshot`, `e2e-browser`, `e2e-service`, `contract` or `load`. `Size` is `small`, `medium` or `large`. `Group` is a group name or `none`.
   - The `Point` cell names the public interface or the system boundary that the test goes through.
   - In the Reason cell, the one-line why comes first, then `; wanted <size>` or the no-group explanation when "Group and size" requires it.
   - The `Command` line is `Command: <command as run, with the worker flag>`. A known command that was not started is `Command: <command>`. A command that started and was then stopped is written as run. `Command: none` means no command is known. `CI=true` is not part of the line. The command is plain text, with no backticks around it.
   - The `Run result` line is `Run result: pass`, `Run result: fail (<names>)` or `Run result: not run (<reason>)`. The files of a language share one command, except the files of an added kind ("Command" in "Tests of an added kind"). The result is per file ("Run result rule"). A name of a failing existing test case has the suffix ` (existing)`. Names are separated by a comma and a space. When the command runs as it is (step 2 of "Timed run" in [review.md](review.md)), only in-scope test cases are kept, so no existing test case is listed.
   - A test case is matched by its file path and its name, so two files may hold the same name.
5. One section `## Group run: <group name>` for each group run ("A tool with no test file").
6. The section `## Found bugs`, only when a test case is a found bug. Its header is `| File | Test | Where | Expected | Source |`. `Where` is the `file:line` of the failing assertion, else the call under test in the test file when the product code failed with an error, panic or crash. `Expected` is the expected value as the assertion writes it. Then the section `## Kept failing`, only when a test case is kept failing. Its header is `| File | Test | Reason |`. Both come after the file sections and the group runs, in this order.
   - Every test case in them is a row of a file table and is named in the `fail` run result of that file. The one exception is a Kept failing row whose Test is `(file)`: it has no row in a file table and is named by its File cell in the `fail` run result of that file.
   - A found bug counts in `fail`. A row is matched to its test file by its File cell.

7. The section `## Proposed large tests`, only when there is a proposal. It is the last section. Its header is `| Kind | Reason | Command |`, with one row for each proposed kind. The cells hold plain text, with no backticks.

The report has no other section. The final message is the report only: write no text before the title and none after the last section. A named candidate file that is no product file, no interface file and no test file of this report is named nowhere in the message.

# Setup module

`/testing setup` writes the repo rules file (`docs/agents/testing.md` in the product repo). Run the steps in this order. Never skip a step and never reorder them. A step that has nothing to do keeps its heading and does nothing.

**Setup takes two turns** when it has something to write. A run that stops in step 1 or has nothing to change in step 4 ends in turn 1 with no draft. Otherwise turn 1 runs steps 1 to 5, shows the draft and ends. It never writes the rules file, whatever the request says about approval. Turn 2 starts with the reply of the user to that draft: load the skill again when it is not in context, then follow the reply rules of step 5 (write and run steps 6 and 7, or, for a reply that writes nothing, go to step 7).

`<skill folder>` is the folder of this skill. `<repo root>` is the git top-level folder of the current folder, else the current folder. The intake script needs Python 3.11 or newer.

Run each command of this file alone, as written, with no pipe, `echo` or other command before or after it.

Setup does not run any test and does not edit any file except the rules file. The one exception is "Adding a tool". A re-run edits the rules file with Edit calls and never rewrites it.

## Step 1: Detect

Run the intake script with the repo root only (no file argument):

```
python3 <skill folder>/scripts/intake.py <repo root>
```

Run this command alone, with no other command in the same Bash call. So a permission rule for the script matches it. Read other files with Read and Glob.

- Exit code 2: report the message and stop.
- Exit code 1 with no JSON on stdout: the command failed. Report the output and stop.
- Exit code 1 with the JSON (`rules.error` is set): show the message and its line (leave out the line when it is null), write nothing and stop.

Keep these keys of the output: `rules.found`, `rules.settings`, `rules.missing_sections`, `rules.unknown_ids`, `rules.disabled_without_reason`, `rules.invalid_settings`, `detected.languages`, `detected.facts`, `detected.large_tools` and `detected.path_patterns`.

`rules.found` false means a **new file**. `rules.found` true means a **re-run**.

On a re-run, show each `rules.invalid_settings` entry (its `path` and `message`) before the interview. Put the entries also in the message of step 5, which ends the turn before the first write. Setup does not repair a recorded key. The user repairs it by hand.

**Re-run guard.** A re-run edits the file only when it holds a closed `toml` block and `rules.missing_sections` has no entry except `commands.<language>` entries. Otherwise show the entries (or say that the file has no `toml` block), write nothing and stop. The user repairs the file by hand, or moves it away and runs setup again.

## Step 2: Interview

Ask six questions, always in this order. Each question can be skipped. A skipped question changes nothing. On a re-run, show the recorded value first. A recorded group or a recorded disabled id is shown and cannot be edited here, except that question 5 can add a key that a recorded group lacks. A skip keeps the recorded value.

1. **Groups.** Skip this question when no language is available (a new file with no detected language), because no group could name a valid language. For each group ask for `name`, `language`, `size` (`small`, `medium` or `large`) and `command`. The `language` is a language of the recorded `[[languages]]` on a re-run, and a detected language on a new file. On a re-run it can also be a detected language that step 4 offers as a new language row: such a group is written only when that row is approved.
2. **Limits.** Ask for `small_ms` and `medium_ms` (positive integers, `medium_ms` not below `small_ms`). An answer for only one limit is compared with the recorded value of the other limit, else with the default of that limit: 100 and 1000.
3. **Rule ids to disable.** Offer the ids of the `## Catalogue` table of [general.md](general.md). Ask for a reason for each id. An id that is typed without a reason is asked once for its reason. With no reason it is not disabled, but it still goes through step 3.
4. **Conventions.** Ask for conventions of the team, one line of prose each.
5. **Large tests.** Ask which added kinds the repo wants: `e2e-browser`, `e2e-service`, `contract` and `load`. For `contract`, also ask if the owner has both services: the answer selects the tool. Skip this question when no language is available, as question 1. Then, for each wanted kind, follow "Large tests" below.
6. **File names.** Ask for the path pattern of the test files of each language, and an optional pattern for each kind. Skip this question when no language is available, as question 1. Then follow "File names" below.

### Large tests

[large.md](large.md) holds the tools, their cost, licence, install commands and files.

- **The repo has a tool** (`detected.large_tools` lists it for the kind): show it, and propose no other tool for that kind, also when large.md does not cover it. With more than one, ask which one the group uses. Schemathesis and oasdiff count as one tool here, because they work together.
- **The repo has no tool**: show the default tool of large.md for the language, with its cost, its licence and the exact install commands and files that setup would add. For `e2e-service`, the user can give service keys in place of a tool: then add no tool.
- **No fitting contract tool**: when the owner does not have both services and the repo has no OpenAPI document (search the repo for a YAML or JSON file with the top-level key `openapi` or `swagger`), say that no default tool fits, propose none and record no group for `contract`.

Then ask for the group of the kind:

- `name`, and `command` (propose the command of large.md).
- `language`: the language of the product code that the tests check. Do not ask when the repo has one language. For Playwright in a Rust repo it is `rust`.
- `size`: only for `contract` (`medium` when both sides run locally, `large` when a test calls a remote service). The other added kinds have the size `large`.
- `root`: only when the config or the manifest of the tool is in another folder than the root of the language. Propose that folder. For Playwright in a Rust repo it is `e2e`.
- The service keys, when the tool does not start the service (see "Services" in [general.md](general.md)): `start`, `stop` and exactly one readiness check (`ready_url`, `ready_port` or `ready_command`), and optionally `ready_timeout_s`. They are recorded together or not at all.

The group has the `kind`. Schemathesis with oasdiff gives two groups of the kind `contract` and the size `medium`: one runs Schemathesis against the local service, with service keys; the other runs `oasdiff breaking --fail-on ERR` between the OpenAPI document on the default branch and the one in the working tree (large.md, "oasdiff").

On a re-run, when a recorded group already runs the tests of a wanted kind, record no second group. Offer the new keys that it lacks (`kind`, `root`, the service keys) as answers for that group. A recorded key of a group is never changed. When the recorded `size` of the group is one that "Large tests" does not allow for the wanted kind, or its recorded `kind` is another kind, offer none of these keys: name in the draft and in the report the recorded `size` or `kind` that the user changes by hand.

Reject an answer, and ask the question again, when it breaks one of these rules: a limit that is not a positive integer; `medium_ms` below `small_ms`; a group `language` that is not a valid language (see question 1); a `size` that is not one of the three; a `size` of an added kind that "Large tests" does not allow; a `root` outside the repo; service keys that are not complete; an empty `command`; a group name that is already used; a pattern that breaks a rule of "Optional keys" in [SKILL.md](SKILL.md); a reason or a convention that is not one non-empty line or that starts with a code fence.

### File names

A pattern is a path with placeholders, as "Optional keys" in [SKILL.md](SKILL.md) says. It is recorded in `[layout.<language>]`: the pattern of the language as `test_path_pattern`, the pattern of a kind in `kind_path_patterns`.

For each language:

- **With detected patterns** (`detected.path_patterns.<language>` is not empty): show each pattern with its count, and propose the first one of the list, which is the most common one.
- **With no detected pattern**: show the default path of the language (TypeScript `<dir>/<stem>.test.<ext>`, Python `tests/test_<stem>.py`, Rust `<package>/tests/<stem>.rs`) and propose to record none.
- **Per kind**: ask for an optional pattern for each kind. For an existing tool of an added kind (`detected.large_tools`), read its config and propose the pattern that the config collects, from the folder of its group. When only the config of the unit test runner collects the tests of the tool (for example Pact or Testcontainers tests under Vitest), propose no pattern for the kind: record one only when the user types it.

A pattern of an added kind can also change the command that question 5 proposed for a new group of that kind, as the commands with no config in [large.md](large.md) say. The draft shows that command, or the open step.

On a re-run, show the recorded patterns first. An answer adds a pattern, or changes a recorded one as an answer for a limit does. A skip keeps it.

A pattern of an added kind is from the root of the first group of that kind with the language of the table.

## Step 3: Unknown ids

When no id was named, this step does nothing.

Otherwise run the intake script on a temporary root, for every named id, with or without a reason. The root is a new folder under the system temp directory. Its name ends with a random 8-character suffix, so that parallel runs do not collide. Make its `docs/agents/testing.md` with the Write tool. Remove nothing. The file holds only this block:

````
```toml
[rules]
disabled = ["<the named ids>"]
```
````

- An id that holds a character other than a letter, a digit or a hyphen is shown as unknown without the run.
- Each id in `rules.unknown_ids` of the output is shown as unknown and is not written.
- Each other id without a reason is reported as "no reason, not disabled".
- The other ids go on.

## Step 4: Draft

A **new file** is drafted whole (see "File layout").

A **re-run** builds a numbered table with the columns `# | Key | Recorded | Detected`. A row is one key of the sections `commands`, `runner`, `layout` or `libraries`. The key is written `<section>.<language>.<key>`, for example `runner.typescript.package_manager`. A key row exists for a language that the recorded `[[languages]]` lists, in these cases:

- The recorded value differs (JSON equality) from a detected value whose status is `detected`.
- The recorded file lacks the key, and detection has a value whose status is `detected` or `default`.

A detected language that the recorded `[[languages]]` does not list gets one **language row**. Its key is `languages.<name>`, its Recorded cell is empty and its Detected cell is the name and the root. It gets no key row. The `root` of a recorded group of an added kind is not offered as a language. The approval of a language row adds the `[[languages]]` table and the per-language tables of that language (see rule (f) of step 5).

The row order is fixed: the language rows first, in the order of `detected.languages`. Then the sections in the order `commands`, `runner`, `layout`, `libraries`, then the languages in the order of `detected.languages`, then the keys in the order of `detected.facts`.

- A detected value with status `default` never replaces a recorded value.
- A key whose detected value is null or whose status is `unknown` is never proposed.
- A value that equals the recorded one is not shown.
- The key `commands.<language>.test` also gets a row when "Default command" proposes a change.
- The keys of `groups`, `limits` and `rules`, the path patterns and the prose are interview keys. They get no row.

**Default command.** When the default test command of a language would also run a new large test, or a new medium `contract` test that needs a service, propose a changed `commands.<language>.test` that leaves those tests out (large.md, "The default command"). The one exception is a recorded pattern of the kind that falls under "Every other pattern" of the commands with no config in [large.md](large.md): keep the default command and report the open step. When it would not run them, propose no change. In Rust, a command with no ignored flag does not change, and a command with a flag that runs ignored tests changes to the same command without that flag (large.md, "Ignored tests in Rust"). In each case name in the draft and in the report the `#[ignore = "<reason>"]` attribute that each such test needs (large.md, "Ignored tests in Rust"). On a new file, the changed command is a part of the draft. On a re-run, it is one row of the table, with the proposed value in the `Detected` column. When the recorded command differs from the detected one, the table still has one row for this key: its `Detected` column holds the recorded command, changed so that it leaves those tests out.

The same holds for such a test that the repo already has. A detected test command never takes this exclusion away. When the recorded command leaves such a test out and the detected command would run it, change the detected command in the same way before you compare the two. The key gets a row only when they still differ.

A key that setup cannot edit safely has no row. List it in the report as **not handled**. These are the not-handled keys:

- A key of a table that has no `[name]` header line of its own in the file (a table written inline or with dotted keys, `limits` and `rules` included, so an answer for them is not handled either).
- A table or section that the file lacks (except `[limits]` and `[rules]`, see rule (c) of step 5).
- A non-empty `groups` array written inline (with no `[[groups]]` header).
- A language row for a file that writes `languages` as a non-empty array inline, or a `commands`, `runner`, `layout` or `libraries` section inline.
- A new key of a recorded group of an inline `groups` array.

A not-handled answer is not written, its prose lines included, and counts as no answer.

**Re-run answer states.** Each interview answer and each row is in exactly one state:

- **written**: valid, handled and approved;
- **dropped**: invalid, declined by the reply, an unknown id, an id with no reason, or an id already recorded with its reason line;
- **not handled**: listed in the report and never written.

Only written items change the file. When no item is written (no answer and no row), show "nothing to change", write nothing, skip Step 6 and go to Step 7.

## Step 5: Approve and write

Show the new file, or the answers and the table, and ask for approval. Write nothing to the rules file before the approval. When a group needs a new tool, show also each install command and each file that setup would add or change, and do nothing of it before the approval.

**End your turn here.** Your final message of this turn holds the heading `## Draft before writing`, then: a new file as the whole file, exactly as it will be written, in a fence of four backticks; a re-run as the invalid entries of step 1, the answers and the table. It also lists the skipped questions, each unknown id and each id that is not disabled, and, when no language was detected, that no language was detected. For a new tool it also lists the install commands and the file changes. The last line asks for the reply with the word `Reply` and then holds exactly this sentence: `Next turn: load the testing skill again and follow setup from step 5, which writes and checks the file.` Make no Write or Edit call of the rules file in this turn. Run no install command in this turn. The approval is only a reply that the user sends after this message. Do this also when the request already gives the answers or the approval, or says that nobody can answer: say that setup writes after the reply.

- New file: the reply is `yes` or `no`.
- Re-run with rows: use the reply grammar of step 2 of "Fix on approval" in [review.md](review.md) (`all`, `none`, a list or a range of row numbers). The reply `answers` writes the answers and no row. It cannot be combined with row numbers, and `all` includes the answers. The interview answers are all or nothing: `none` writes nothing, and any other reply writes every answer that was not dropped, with the chosen rows.
- Re-run with answers and no row: the reply is `yes` or `no`.
- An invalid reply edits nothing, names the invalid part and waits.
- A reply that writes nothing (`no`; for a re-run with rows also `none`) adds no tool, changes no file, skips Step 6 and goes to Step 7, which reports "declined".

### Adding a tool

After an approval, add each approved tool before you write the rules file. This is the one case where setup edits files other than the rules file.

1. Run the install command of large.md with the package manager of the repo, as a development dependency. For Playwright in a Rust repo, first create the folder `e2e` with its own `package.json` through npm.
2. Only when the command succeeds, add the smallest config of large.md, which puts the tests of the kind in their own folder. It collects the recorded pattern of the kind (answered in question 6 or already recorded), and the default path of [general.md](general.md) only when there is no such pattern.
3. Install nothing that the package manager of the repo cannot add as a development dependency: for k6, oasdiff, and Schemathesis in a Rust or TypeScript repo, print the install command for the user. In a Python repo with no `uv.lock` and no `poetry.lock`, print the install command and edit no requirements file. In each of these cases the group is still recorded, and the report names the command as an open step for the user. The browser download of Playwright is an open step too.

**Failed install.** Report it with its output, leave the files as they are and record no group for that kind. Keep the default command as it is when no other new test needs the change. The other approved answers are still written.

### Writing the rules file

A new file is written with the Write tool. A re-run edits the existing file with Edit calls. One Edit changes or adds one key, one table or one line. The placement rules are:

- (a) A recorded key is changed on its own line. A multi-line array is edited as a whole.
- (b) A missing key of an existing table is added on the line after the header of that table.
- (c) A `[limits]` or `[rules]` table that the file holds in no form (no header, no inline table, no dotted key) is added at the end of the `toml` block, before the closing fence. It holds every answered key, in one Edit.
- (d) A new group is added as a `[[groups]]` table at the end of the block. A bare `groups = []` line, when present, is removed with its own Edit.
- (e) A disabled id is added to the `disabled` array of `[rules]` by rule (a), (b) or (c). It also gets its line `- <ID>: <reason>` under `## Disabled rules`. Each is skipped when it is already present. A convention gets its line `- <text>` under `## Conventions`. Add a heading at the end of the file when it is absent.

- (f) An approved language row adds, at the end of the block, the `[[languages]]` table and each of `[commands.<name>]`, `[runner.<name>]`, `[layout.<name>]` and `[libraries.<name>]` that the file lacks, with the content that "File layout" gives for a new file. A bare `languages = []` line, when present, is removed with its own Edit: with it, the file is not valid TOML.
- (g) A path pattern is a key of the `[layout.<language>]` table. A missing `test_path_pattern` or `kind_path_patterns` follows rule (b), with `kind_path_patterns` as one inline table that holds every answered kind. A kind that an existing `kind_path_patterns` lacks changes that line by rule (a).
- (h) A new key of a recorded group is added on the line after the `name` line of its `[[groups]]` table, one Edit for each key. The service keys are one Edit.

A re-run cannot change a recorded key of a group, remove a group, or edit or remove a recorded disabled id. The user edits those by hand. A group name that is already recorded is rejected, as in step 2.

## Step 6: Check

Run the intake script on the repo root again. Run this command alone, as in Step 1. Run it after the write, also when an earlier run of it was denied or failed.

- New file: exit code 0, `rules.found` true, no `unknown_ids`, no `disabled_without_reason`, no `invalid_settings`, and `missing_sections` empty. The one **expected gap** is allowed: a `commands.<language>` entry for a language whose test command detection could not find. It is reported, not fixed.
- Re-run: exit code 0, no entry in `unknown_ids`, `disabled_without_reason` or `invalid_settings` that the Step 1 output did not have, and no `missing_sections` entry beyond those of Step 1. The one exception is the `commands.<language>` entry of an added language whose test command is unknown: accept it, report it as an open step, and invent no command.

On a failure, fix the file with Edit and check again, at most 2 times. Then report the failure.

## Step 7: Report

State what was written: the path, and "new file", or the number of changed values (the approved rows plus the written answers; a language row is one row; an answer is one group, one new key of a recorded group, one limit, one path pattern, one disabled id or one convention), or "declined", or "nothing to change". Also state:

- each tool that was added, with its files;
- each failed install;
- each open step of an added kind: an install command or a browser download that the user runs, or, in a `unittest` repo, a package folder that the default command still runs (large.md, "The default command"), or the two commands that a recorded pattern does not change (large.md, "Every other pattern");
- each wanted kind with no fitting tool and no group;
- each key that was skipped;
- each key that is not handled;
- each unknown id;
- one result line for each recorded pattern, so that no check is left out without a trace. The line is one of these:
  - `<pattern> is selected by group <name>.`
  - `No group selects <pattern>.`
  - `Check unconfirmed for <pattern>: group <name> is unreadable.`

  Not every recorded group counts: a group of an added kind, such as a `contract` group, never counts for the pattern of the language or of a present kind, also when its command selects those files. Do this check for each recorded pattern before you write the report. Read "Size and group of a test case" and "Groups and the present rules" in [general.md](general.md) first.
  1. Take the groups that count. Only a group of the language of the pattern can count, for every kind of pattern. A group of another language never counts, also when it is unreadable. For the pattern of the language or of a present kind: the groups without an added kind. For the pattern of an added kind: the groups of the same kind, and the groups with no `kind`. So a group of a present kind does not count for a pattern of an added kind.
  2. A command with no selector selects what its runner collects, by its default file patterns and its config. Read that config before you decide, and write no result line before you have read it. A k6 command with no script is different: it selects each file at the recorded `load` pattern, else at the default path ([large.md](large.md), "k6").
  3. When a group that counts selects a file at the pattern, write the "is selected by" line.
  4. When no group that counts is known to select it, and a group that counts is unreadable (for example its command is `make integration`), write the "Check unconfirmed" line, because that group might select the file.
  5. In each other case, write the "No group selects" line. Write it also when no group counts at all. For example, the only recorded group is a `contract` group: no group counts for the pattern of the language, so write "No group selects" for that pattern.
- each fact that detection could not find (name the language of the expected gap once);
- for an added language with no test command, the open step: record `commands.<language>.test` by hand;
- when no language was detected, that no language was detected;
- when `rules.invalid_settings` of step 1 is not empty, the one line `Invalid settings, ignored: <path> (<message>)[; ...].`

## File layout

A new file always holds the six required sections: `languages`, `commands`, `groups`, `runner`, `layout` and `libraries`. So a skipped question can leave only a key unset, never a required section missing.

The file holds, in this order:

1. The title line `# Test rules`.
2. One fenced `toml` block.
3. The prose section `## Disabled rules` with the lines `- <ID>: <reason>`, only when it has a line.
4. The prose section `## Conventions` with one `- ` line each, only when it has a line.

The block order is `[[languages]]` (the name and root of each detected language), `commands`, `groups`, `runner`, `layout`, `libraries`, then `limits` and `rules` only when answered.

- An empty array of tables (`languages` or `groups` with no entry) is the bare line `languages = []` or `groups = []` at the very top of the block, before any table header. A bare key after a header belongs to that table.
- Each group is a `[[groups]]` table with the keys `name`, `language`, `size` and `command`. A group of an added kind has also `kind`, and `root`, `start`, `stop`, the readiness check and `ready_timeout_s` when they are recorded.
- A skipped limits question writes no `[limits]`. A skipped disabled question writes no `[rules]`. A skipped groups question writes `groups = []`.
- Each per-language table (`[commands.<language>]`, `[runner.<language>]`, `[layout.<language>]`, `[libraries.<language>]`) holds every detected fact of its section whose value is not null and whose status is `detected` or `default`. A per-language table is always written, even when it has no key. `[layout.<language>]` also holds the answered `test_path_pattern` and `kind_path_patterns`.
- A list is a TOML array. A table is an inline table. A string is written with TOML escapes for `"` and `\`. A key that is not a bare TOML key is quoted.
- A repo with no Rust, TypeScript or Python manifest gets the six sections with `languages = []`, `groups = []` and empty tables. The report says that no language was detected.

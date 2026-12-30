---
name: testing
description: Use when writing or reviewing automated tests in a product repo, or when the user calls `/testing setup`, `/testing write` or `/testing review`. Setup writes the repo test rules file, write writes runnable tests for a change, and review judges existing tests against a rule catalogue. Load it again before you apply a reply to a `testing review` or `testing write` report.
---

# Testing

This skill helps write and judge runnable tests: fast, isolated, safe to run in parallel, and grouped so that a change can run only its own group. This file is the router. It reads the repo rules file and loads only the modules that the task needs.

## Modes

- `/testing setup`: detect the repo test facts, ask a short interview and write the repo rules file. See [setup.md](setup.md) and the setup flow below.
- `/testing review`: judge existing tests against the rule catalogue, report by severity, then fix only the approved findings. Review knows the kind of each test file, checks large tests and reports a new or renamed test file that breaks a recorded path pattern. It never runs a "test that review does not run" ([general.md](general.md)). See [review.md](review.md) and the review flow below.
- `/testing write`: write runnable tests for a change at the recorded path patterns, run them and report. `/testing write <kind> <files>` creates the tests of one added kind (`e2e-browser`, `e2e-service`, `contract` or `load`): it starts the service of the group when it is not up, runs only the test files that it wrote, with the command of the group, stops what it started and reports. When something is missing, it creates no file and says why. For Schemathesis and oasdiff, `/testing write contract <files>` runs the recorded groups and creates no file. Without a named kind, write creates no large test: it proposes one, with the reason and the command, when the change needs it, also for a change of only an OpenAPI document or a `.sql` file. See [write.md](write.md) and the write flow below.

## Setup flow

For `/testing setup`, follow these steps in order:

1. Load [general.md](general.md). It is always loaded. Its catalogue table lists the rule ids that the interview offers.
2. Load [large.md](large.md) and [setup.md](setup.md) and follow setup.md. It runs the intake script itself (see "Rules file"), so this flow step runs no intake. It loads no language entry.
3. The first turn never writes the rules file: when there is something to write, it ends with the draft (step 5 of [setup.md](setup.md)), also when the request says to approve and write. Write only after a reply to that draft.

## Review flow

For `/testing review`, follow these steps in order:

1. Scope. Take the candidate files, without a name filter: the paths the user names (a directory means the files below it that git does not ignore), else the changed files (`git diff --name-only` against the default branch, plus the working-tree changes).
2. Intake. Run the intake script (see "Rules file") with the repo root and the candidate files. Then keep the files in scope by `detected.roles`: each file with the role `test`, and each file with the role `support` that fits the name-only rule (a path part is `test`, `tests` or `__tests__`, or the file name matches `*.test.<ext>`, `*.spec.<ext>`, `test_*` or `*_test.<ext>`). A path that does not exist is not kept. A path that the user names must be kept: "Scope" in [review.md](review.md) checks it and stops with a question when it fails. When no file is kept, stop and ask the user which files to review. Exit code 0 and exit code 1 both print the JSON, and you continue (exit code 1 with the JSON on stdout means that `rules.error` is set: this is a fallback, not a failed command). Exit code 1 with no JSON is a failed command: report the output and stop. Exit code 2 is a usage error: report the message, run no check and stop.
3. General. Load [general.md](general.md). It is always loaded.
4. Entries. For each distinct `entries` value of the files in scope, other than `general`, load `entries/<value>.md` when that file exists. When it does not exist, or when every file is `general`, use the general guidance only. Load [large.md](large.md) too when the user names an added kind, when a recorded group has the size `large` or an added kind, or when a file in scope has an added kind ("Kind of a file" in [general.md](general.md)).
5. Review. Load [review.md](review.md) and follow it.

## Write flow

For `/testing write`, follow these steps in order:

1. Scope. When the first argument is an added kind, or the request names one, or the user accepts a proposed row of the latest write report, that is the kind of the run, and the argument is no candidate file. The files of an accepted row are the named files of the run: the files of its `Command` cell, or, for a cell with no file (`none (...)`), the files in the title of that report. An argument that is both a kind name and an existing path is the kind. Take the candidate files of the change, without a name filter, as step 1 of the review flow.
2. Intake. Run the intake script (see "Rules file") with the repo root and the candidate files. Exit codes 0 and 1 are read as in step 2 of the review flow. When intake fails (exit code 2, or exit code 1 with no JSON), ask nothing: write the failed-intake report (see "Report contract" in [write.md](write.md)) and stop. Then keep by `detected.roles` the product files (each file with the role `product`) and the interface files (each file with the role `interface`, see "Interface files" in [write.md](write.md)). A file that the user names is a product file unless its role is `test` or `interface`. A path that does not exist is not a product file. A candidate that is not kept is not in the title of the report and gets no `Not written:` line. When no product file and no interface file is kept, ask nothing: write the empty-scope report (see "Report contract" in [write.md](write.md)) and stop.
3. General. Load [general.md](general.md). It is always loaded.
4. Entries. As step 4 of the review flow. An interface file can have any `entries` value: load for it the entry of the language that "Interface files" in [write.md](write.md) gives, in place of the entry of that value. Read that `entries/<language>.md` also when the run writes no test and only proposes one. Write also loads [large.md](large.md) for a proposal ("Proposals" in [write.md](write.md)).
5. Write. Load [write.md](write.md) and follow it.

## Rules file

The repo rules live in `docs/agents/testing.md` of the product repo. The intake script checks them. It needs Python 3.11 or newer (`tomllib`):

```
python3 <skill folder>/scripts/intake.py <repo root> [file ...]
```

It prints one JSON object with the keys `rules` and `detected`. The `rules` object has the keys `found`, `settings`, `missing_sections`, `disabled_without_reason`, `unknown_ids`, `invalid_settings` and `error`. The `detected` object has six keys:

- `languages`: a list of `{name, root, manifest}` for `rust`, `typescript` and `python`. The `manifest` is `null` when the root holds none. The manifests of `python` are `pyproject.toml`, `setup.py` and `setup.cfg`. A folder of a browser tool is no TypeScript root (see below). The manifest in the `root` of a recorded group of an added kind, other than the repo root, gives no language root.
- `entries`: for each `[file ...]` argument, the language entry to load: `rust`, `typescript`, `python` or `general`. In a folder with manifests of two or more languages, the file extension decides. A path outside the repo root is a usage error (exit code 2).
- `roles`: for each `[file ...]` argument, its role (see "File roles").
- `facts`: for each listed language, the detected test facts. Each fact is `{value, status, source}`. The `status` is `detected`, `default` or `unknown`. The script always prints them. Use them when the rules file is missing or malformed.
- `large_tools`: for each added kind, the list of the tools found, in alphabetical order. The script reads manifests, tool config files, imports in test files and the commands of recorded groups. It knows `playwright`, `cypress`, `thirtyfour`, `fantoccini`, `testcontainers`, `pact`, `schemathesis`, `oasdiff`, `k6`, `locust` and `artillery`.
- `path_patterns`: for each listed language, a list of `{pattern, count}`. The `pattern` is a candidate path of the test files, from the language root. The `count` is the number of test files that fit it and that belong to a product file that exists. A file that fits two candidates counts for the first one. The list holds each candidate with a count above zero, the highest count first, and is empty when no file fits. Setup proposes from it and does not copy it into the rules file.

A folder with a `package.json` is no TypeScript root when all of these hold: the manifest names Playwright or Cypress, it has no `dependencies` (only `devDependencies`), it has no script `dev`, `start` or `build`, the folder has no `src` folder, and a folder above it holds a manifest. A root that `[[languages]]` records always counts.

### Optional keys

Every key in this section is optional. A rules file with none of them works as before.

A `[[groups]]` table can hold:

- `kind`: `unit`, `integration`, `property`, `snapshot`, `e2e-browser`, `e2e-service`, `contract` or `load`. The last four are the **added kinds**. A group of the kind `e2e-browser`, `e2e-service` or `load` has the size `large`.
- `root`: the folder from the repo root where the command runs. Only a group of an added kind has it. The default is the root of the language of the group.
- The service keys, only for a group of an added kind: `start`, `stop` and exactly one readiness check (`ready_url`, `ready_port` or `ready_command`). These three parts are recorded together or not at all. `ready_timeout_s` is a positive integer with the default 60.

A `[layout.<language>]` table can hold `test_path_pattern` (a text) and `kind_path_patterns` (a table from a kind to a text). A pattern is a path from the language root. For an added kind, it is from the root of the first recorded group of that kind with the language of the table; with no such group, from the language root. The placeholders are `<stem>` (required, exactly once, in the last path part), `<ext>`, `<dir>`, `<subdir>` (`<dir>` without its first folder) and `<package>` (the folder of the nearest manifest of the language at or above the product file). `<stem>` is the stem of the product file as the language entry defines it, and for a file with the role `interface` it is the file name without its extension. `<ext>` is the extension of the product file. In a pattern of an added kind, `<ext>` is the extension of the default path of that kind for the language, whatever the product file has. `<dir>` is the folder of the product file. A placeholder that is empty, or is the root itself, is dropped with its slash. A pattern that gives the product file itself (for example `<dir>/<stem>.<ext>`) is invalid: a file name `<stem>.<ext>`, or `<stem>` with a product extension of the language, is invalid unless a folder of the pattern is `test`, `tests` or `__tests__`. A `<dir>`, `<subdir>` or `<package>` written directly before or after the file name does not change this. The exception is `<stem>.<ext>` in the Rust `e2e-browser` and `load` patterns and in the Python `load` pattern, because their `<ext>` is `.ts` or `.js`. A `[layout.rust]` pattern whose file name ends in `.rs`, also through `<ext>`, has the folder `tests` directly before the file name.

The intake script checks these keys. It lists each broken one in `rules.invalid_settings` as `{path, message}`. What is broken is dropped from `rules.settings`: a broken `kind` also drops `root` and the service keys, and one broken service key drops all of them. So the default applies. The exit code does not change. Setup, write and review name the entries once, in one note line.

### File roles

The first role that applies wins:

1. `support`: `conftest.py` ([pytest](https://docs.pytest.org/en/stable/reference/fixtures.html)), `setup.py` ([setuptools](https://setuptools.pypa.io/en/latest/userguide/quickstart.html)), `noxfile.py` ([nox](https://nox.thea.codes/en/stable/config.html)) or `*.config.<ext>`, in any folder.
2. `test`: any of these:
   - The file fits the name-only rule of step 2 of the review flow.
   - The file name matches `test*.py` and the file imports `unittest` ([unittest](https://docs.python.org/3/library/unittest.html)).
   - The file fits the `python_files` setting of the pytest config of its Python root ([pytest](https://docs.pytest.org/en/stable/explanation/goodpractices.html)).
   - The file name matches `*.e2e.<ext>` or `*.cy.<ext>` ([Cypress](https://docs.cypress.io/app/core-concepts/writing-and-organizing-tests)).
   - The file fits a recorded pattern: a path fits a pattern by its form only. `<stem>` and `<ext>` stand for a non-empty text without a slash. `<dir>`, `<subdir>` and `<package>` stand for any folder path, also none. No product file has to exist.
   - The file has a product extension, and a path operand of a recorded group of an added kind names it or a folder above it, or is a glob that matches one of these.
   - The file imports a module that only tests use: `@playwright/test` ([Playwright](https://playwright.dev/docs/writing-tests)), `cypress` ([Cypress config](https://docs.cypress.io/app/references/configuration)), `k6` or `k6/<name>` ([k6](https://grafana.com/docs/k6/latest/using-k6/modules/)), or `locust` ([Locust](https://docs.locust.io/en/stable/writing-a-locustfile.html)). A type-only statement with `from` (`import type ... from` or `export type ... from`, [TypeScript 3.8](https://www.typescriptlang.org/docs/handbook/release-notes/typescript-3-8.html)) does not count. A product file that imports another module of a browser tool stays a product file.
3. `product`: a file with the extension `.rs`, `.ts`, `.tsx`, `.js`, `.mjs`, `.cjs` or `.py`.
4. `interface`: a `.sql` file, or a YAML or JSON file with the top-level key `openapi` ([OpenAPI](https://spec.openapis.org/oas/latest.html)) or `swagger` ([Swagger 2.0](https://swagger.io/specification/v2/)). A group command that names the document does not change its role.
5. `other`: every other file.

The role from a command is read from the usual command forms of the known test tools. A recorded path pattern decides the role when a command is not read right.

## Modules

- [general.md](general.md): the always-loaded general file. It holds the rule catalogue, the rule text of each checked rule id, and three sections of rule text without an id (kinds of tests, test points, design topics).
- [large.md](large.md): the tool facts and the how-to of the added kinds, and the how-to of `LRG-01` and `LRG-02`. Setup loads it always. Review and write load it for an added kind that the user names, for a recorded group of the size `large` or an added kind, or a file of an added kind. Write also loads it for a proposal.
- [entries/rust.md](entries/rust.md): the Rust entry. It holds the Rust commands, the group selector table, the confirmed runner facts, the layout and path derivation, the library how-to, and the how-to and check details of each rule id.
- [entries/typescript.md](entries/typescript.md): the TypeScript/Node entry (Vitest, Jest and `node:test` runners). It holds the command forms of each runner, the group selector tables, the confirmed runner facts, the test location for write, the library how-to, and the how-to and check details of each rule id that applies to TypeScript.
- [entries/python.md](entries/python.md): the Python entry (pytest, and `unittest` in a short section). It holds the commands, the group selector table, the confirmed runner facts, the test location for write, the library how-to, and the how-to and check details of each rule id that applies to Python.
- [setup.md](setup.md): the setup mode steps, the interview and the layout of the rules file.
- [review.md](review.md): the review mode steps, the report contract and the fix flow.
- [write.md](write.md): the write mode steps, the report contract and the rules for run results, sizes, libraries, test location and test wrong or product wrong.
- [scripts/grade_testing_report.py](scripts/grade_testing_report.py): the report grader. It checks a review report against the report contract, the rule ids and the severities.
- [scripts/grade_testing_setup.py](scripts/grade_testing_setup.py): the setup grader. It checks a written rules file through the intake script (intake clean, approved values changed, other values and prose kept, skipped keys unset).
- [scripts/grade_testing_write.py](scripts/grade_testing_write.py): the write grader. It checks a write report against the report contract, and a written test file against an expectation file.
- [scripts/intake.py](scripts/intake.py): the intake script. It reads the rules file, holds the rule catalogue (`CATALOG`: each rule id with its severity) and uses no network.

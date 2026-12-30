# Large tests

This file holds the tool facts and the how-to of the added kinds (`e2e-browser`, `e2e-service`, `contract` and `load`). [general.md](general.md) holds the kinds, the sizes, the default paths and the rule text. This file holds neither: it names a default path only where a tool needs it. It does hold the how-to of `LRG-01` and `LRG-02`.

## Tools

| Kind | Rust | TypeScript | Python |
|---|---|---|---|
| `e2e-browser` | Playwright in TypeScript, in its own folder | Playwright | pytest-playwright |
| `e2e-service` | Testcontainers | Testcontainers | Testcontainers |
| `contract` | Pact when the owner has both services; Schemathesis with oasdiff for one service with an OpenAPI document | same | same |
| `load` | k6 | k6 | k6 |

- A repo that already has a tool for a kind keeps it, also a tool that this file does not cover (for example Locust, Artillery, thirtyfour or fantoccini). Propose no other tool for that kind.
- Cypress is used only where the repo has it.
- When the owner does not have both services and the repo has no OpenAPI document, no default tool fits `contract`.
- Pact files in the repo are enough. Set up no broker.
- Keep the retries of each tool off.

## Cost and licence

| Tool | Licence | Cost |
|---|---|---|
| Playwright | Apache-2.0 ([licence](https://github.com/microsoft/playwright/blob/main/LICENSE)) | free; a download of the browsers ([browsers](https://playwright.dev/docs/browsers)) |
| pytest-playwright | Apache-2.0 ([licence](https://github.com/microsoft/playwright-pytest/blob/main/LICENSE)) | free; a download of the browsers ([install](https://playwright.dev/python/docs/intro)) |
| Testcontainers | TypeScript MIT ([licence](https://github.com/testcontainers/testcontainers-node/blob/main/LICENSE)), Python Apache-2.0 ([package](https://pypi.org/project/testcontainers/)), Rust MIT or Apache-2.0 ([crate](https://crates.io/crates/testcontainers)) | free; a container engine ([containers](https://node.testcontainers.org/features/containers/)) |
| Pact | MIT for TypeScript ([licence](https://github.com/pact-foundation/pact-js/blob/master/LICENSE)) and Python ([package](https://pypi.org/project/pact-python/)); Rust `pact_consumer` MIT and Apache-2.0 ([crate](https://crates.io/crates/pact_consumer)), `pact_verifier` MIT ([crate](https://crates.io/crates/pact_verifier)) | free without a broker |
| Schemathesis | MIT ([package](https://pypi.org/project/schemathesis/)) | free; a running service |
| oasdiff | Apache-2.0 ([licence](https://github.com/oasdiff/oasdiff/blob/main/LICENSE)) | free; a program that the user installs |
| k6 | AGPL-3.0 ([licence](https://github.com/grafana/k6/blob/master/LICENSE.md)) | free; a program that the user installs; it uses every CPU core it can ([guide](https://grafana.com/docs/k6/latest/testing-guides/running-large-tests/)) |
| Cypress | MIT ([licence](https://github.com/cypress-io/cypress/blob/develop/LICENSE)) | not proposed; from 16.7.0 a parallel run needs no cloud service; Cypress Cloud balances the specs across machines, also in its free plan, which limits the test results ([guide](https://docs.cypress.io/app/guides/parallelization), [pricing](https://www.cypress.io/pricing)) |

## Install commands and files

A development dependency is added with the package manager of the repo:

- TypeScript: `npm install --save-dev <package>` ([npm](https://docs.npmjs.com/cli/v11/commands/npm-install)), `pnpm add -D <package>` ([pnpm](https://pnpm.io/cli/add)), `yarn add --dev <package>` ([Yarn](https://yarnpkg.com/cli/add)) or `bun add --dev <package>` ([Bun](https://bun.sh/docs/cli/add)).
- Python: `uv add --dev <package>` with `uv.lock` ([uv](https://docs.astral.sh/uv/concepts/projects/dependencies/)), `poetry add --group dev <package>` with `poetry.lock` ([Poetry](https://python-poetry.org/docs/managing-dependencies/)). With no lock file, add nothing: print `pip install <package>` as an open step for the user and edit no requirements file.
- Rust: `cargo add --dev <package>` ([cargo](https://doc.rust-lang.org/cargo/commands/cargo-add.html)).

The smallest config puts the tests of a kind in their own folder and collects the default path of [general.md](general.md). When the user records a pattern for the kind, the config collects that pattern instead.

Some commands of this file name the default folder or glob, and no config stands behind them: `pytest tests/e2e` of pytest-playwright, and the `node --test`, `pytest` and `unittest` commands of "Testcontainers" and "Pact". A recorded pattern of the kind changes such a command of a new group only when the pattern has its own folder and a file name that the runner collects. A command that the user types is never rewritten. "Every other pattern" below also covers each typed command that does not collect the recorded pattern, whatever the pattern is.

- **Own folder**: `<folder>` is the folders of the pattern before its first part with a placeholder, for example `tests/browser` in `tests/browser/test_<stem>.py`. There is at least one. Below it, no file is a product file, and no file is a test file that the pattern does not fit.
- **Collected file name**: for pytest, the file name of the pattern fits `python_files` (the repo setting, else the default patterns of "The default command"). For `unittest`, it fits `test*.py`, and the pattern has no further folder after `<folder>`, because discovery enters no subfolder without `__init__.py`. `node --test` collects each file that its glob matches. Sources: [pytest](https://docs.pytest.org/en/stable/reference/reference.html), [unittest](https://docs.python.org/3/library/unittest.html), [node](https://nodejs.org/api/test.html).
- **The command**: `pytest <folder>`, `python -m unittest discover -s <folder>` or `node --test "<folder>/**/<glob>"`, where `<glob>` is the file name of the pattern with each placeholder replaced by `*`. A Python command keeps the prefix `uv run` or `poetry run` of the command that it replaces. "The default command" then applies to the recorded pattern.
- **Every other pattern**: keep the command of the group and the default command, also when the default command would run the new test, and name both in the report as an open step for the user.

| Tool | Packages | Files that setup adds |
|---|---|---|
| Playwright, TypeScript | `@playwright/test` ([intro](https://playwright.dev/docs/intro)) | `playwright.config.ts` with `testDir: 'tests/e2e'` and `testMatch: '**/*.e2e.ts'` ([config](https://playwright.dev/docs/test-configuration)) |
| Playwright, Rust repo | `@playwright/test`, in the folder `e2e` | the folder `e2e` with its own `package.json` from `npm init -y` ([npm](https://docs.npmjs.com/cli/v11/commands/npm-init)), and `e2e/playwright.config.ts` with `testDir: 'tests'` and `testMatch: '**/*.e2e.ts'` |
| pytest-playwright | `pytest-playwright` ([intro](https://playwright.dev/python/docs/intro)) | none: pytest collects `test_*.py` in `tests/e2e/` ([pytest](https://docs.pytest.org/en/stable/reference/reference.html)) |
| Testcontainers | `testcontainers` ([TypeScript](https://node.testcontainers.org/features/containers/), [Python](https://testcontainers-python.readthedocs.io/en/latest/), [Rust](https://docs.rs/testcontainers/latest/testcontainers/)) | TypeScript only: the service config of the runner (see "Testcontainers") |
| Pact | `@pact-foundation/pact` ([pact-js](https://github.com/pact-foundation/pact-js)), `pact-python` ([pact-python](https://github.com/pact-foundation/pact-python)), `pact_consumer` and `pact_verifier` ([Rust](https://docs.pact.io/implementation_guides/rust)) | TypeScript only: the contract config of the runner, as for Testcontainers |
| Schemathesis | `schemathesis` in a Python repo ([quick start](https://schemathesis.readthedocs.io/en/stable/quick-start/)) | none. In a Rust or TypeScript repo, add nothing: print `pip install schemathesis` for the user |
| oasdiff | none: print `brew install oasdiff`, or the install script of the docs, for the user ([docs](https://www.oasdiff.com/docs)) | none |
| k6 | none: print the install command of the system for the user ([install](https://grafana.com/docs/k6/latest/set-up/install-k6/)) | none |

The browsers of Playwright are no package of the repo. Setup does not download them. It names `npx playwright install` ([browsers](https://playwright.dev/docs/browsers)), or `playwright install` with the prefix of the repo for Python ([intro](https://playwright.dev/python/docs/intro)), as an open step for the user.

## The default command

A new large test must not run with the default test command of its language. For Vitest, Jest, `node --test` and pytest, check what the command collects. The command collects the new test when all of these are true for its exact path:

1. The command reaches the path. Its path operands and file filters limit the files. `roots` of a Jest config limits them too ([Jest](https://jestjs.io/docs/configuration)). `test.dir` or `--dir` of Vitest limits them too ([Vitest](https://vitest.dev/config/dir)). `testpaths` of pytest limits them only when the command has no path operand ([pytest](https://docs.pytest.org/en/stable/reference/reference.html)).
2. The path fits a pattern: a glob operand of `node --test` replaces the default patterns ([node](https://nodejs.org/api/test.html)), else a pattern of the repo config (for example `include`, `testMatch`, `testRegex` or `python_files`), else a default pattern below.
3. No exclude setting of the repo config or of the command leaves the path out.

When the command collects the new test, the changed command leaves the folder out. Else the command does not change.

For pytest, the changed command adds `--ignore=<folder>` for each folder of a large test ([pytest](https://docs.pytest.org/en/stable/example/pythoncollection.html)), for example `pytest --ignore=tests/e2e --ignore=tests/service`.

- Vitest, default `include`: `**/*.{test,spec}.?(c|m)[jt]s?(x)` ([Vitest](https://vitest.dev/config/include)).
- Jest, default `testMatch`: `**/__tests__/**/*.?([mc])[jt]s?(x)` and `**/?(*.)+(spec|test).?([mc])[jt]s?(x)` ([Jest](https://jestjs.io/docs/configuration)).
- `node --test` with no file operand: `**/*.test.{cjs,mjs,js}`, `**/*-test.{cjs,mjs,js}`, `**/*_test.{cjs,mjs,js}`, `**/test-*.{cjs,mjs,js}`, `**/test.{cjs,mjs,js}` and `**/test/**/*.{cjs,mjs,js}`. Unless `--no-strip-types` is given, also the same six patterns with `{cts,mts,ts}` ([node](https://nodejs.org/api/test.html)).
- pytest, default `python_files`: `test_*.py` and `*_test.py` ([pytest](https://docs.pytest.org/en/stable/reference/reference.html)).
- A medium `contract` test that needs a service (a provider outside its test process) is left out in the same way.
- `unittest`: discovery enters a subfolder only when it holds `__init__.py` ([unittest](https://docs.python.org/3/library/unittest.html)). Setup adds no `__init__.py` in the folder of a large test, so `python -m unittest` does not run it, and the command does not change. When that folder already holds `__init__.py`, `unittest` has no option to leave it out: keep the command, and name the open step in the report: the default command still runs these tests, so remove `__init__.py` from that folder or move the tests. The same holds for a medium `contract` test that needs a service.
- Rust: see "Ignored tests in Rust".

## Ignored tests in Rust

A large Rust test, and a medium `contract` test that needs a service, have the attribute `#[ignore = "<reason>"]` ([reference](https://doc.rust-lang.org/reference/attributes/testing.html)). A command with no ignored flag does not run it, so such a default command does not change. A default command with `--ignored`, `--include-ignored`, `--run-ignored only` or `--run-ignored all` runs the ignored tests: propose the same command without that flag. The group command has a flag: `cargo nextest run --run-ignored only` ([nextest](https://nexte.st/docs/running/)) or `cargo test -- --ignored` ([book](https://doc.rust-lang.org/book/ch11-02-running-tests.html)). `--include-ignored` and `--run-ignored all` run the ignored and the other tests.

## Playwright

- **Command**: `npx playwright test`, in the folder of `playwright.config.ts` ([CLI](https://playwright.dev/docs/test-cli)).
- **Selects files**: path operands, which are regular expressions on the test file path, and `--project` are readable. `-g`, `--grep`, `--grep-invert` and a tag filter are unreadable ([CLI](https://playwright.dev/docs/test-cli)).
- **Named files**: `npx playwright test <files>` ([CLI](https://playwright.dev/docs/test-cli)).
- **2 workers**: `--workers=2` ([CLI](https://playwright.dev/docs/test-cli)).
- **Free port**: start the server on port 0 and let `webServer.wait.stdout` read the port from its output into an environment variable through a named group ([web server](https://playwright.dev/docs/test-webserver)).
- **Executed test**: with `--reporter=list`, one line per test with its title ([reporters](https://playwright.dev/docs/test-reporters)). Each run of write has this argument.
- **Collects**: the `testDir` and `testMatch` of the config; with no `testMatch`, `**/*.@(spec|test).?(c|m)[jt]s?(x)` ([config](https://playwright.dev/docs/test-configuration)).
- **A config with `webServer`**: write runs a group with no service keys and such a config without `CI=true` and with `--reporter=list`, so that the usual form `reuseExistingServer: !process.env.CI` uses a service that already runs ([web server](https://playwright.dev/docs/test-webserver)). When Playwright still refuses the port, the result is `not run (start failed: <reason>)`, with no fix try and no `## Kept failing` row.

## pytest-playwright

- **Command**: `pytest tests/e2e`, with the prefix `uv run` or `poetry run` of the repo ([plugin](https://playwright.dev/python/docs/test-runners)).
- **Selects files**: the selector table of the Python entry applies: path operands and node ids are readable.
- **Named files**: `pytest <files>` ([usage](https://docs.pytest.org/en/stable/how-to/usage.html)).
- **2 workers**: `-n 2`, with pytest-xdist ([plugin](https://playwright.dev/python/docs/test-runners)).
- **Free port**: a session fixture starts the server on port 0, reads the port with `getsockname()` ([socket](https://docs.python.org/3/library/socket.html)) and gives the address as the base URL ([plugin](https://playwright.dev/python/docs/test-runners)).
- **Executed test**: with `-v`, the line `<path>::<name> PASSED` or `FAILED` ([output](https://docs.pytest.org/en/stable/how-to/output.html)).
- **Collects**: the `python_files` and `testpaths` of the pytest config ([pytest](https://docs.pytest.org/en/stable/reference/reference.html)).

## Testcontainers

A test starts each real dependency itself, so the group needs no service keys.

- **Command**: the runner of the language. TypeScript: `npx vitest run --config vitest.service.config.ts` with `include: ['tests/service/**/*.e2e.ts']` ([config](https://vitest.dev/config/include)), `npx jest --config jest.service.config.js` with `testMatch: ['**/tests/service/**/*.e2e.ts']` ([Jest](https://jestjs.io/docs/cli)), or `node --test "tests/service/**/*.e2e.ts"` ([node](https://nodejs.org/api/test.html)). Python: `pytest tests/service`, or in a `unittest` repo `python -m unittest discover -s tests/service`, with the prefix of the default command ([unittest](https://docs.python.org/3/library/unittest.html)). Rust: see "Ignored tests in Rust".
- **Selects files**: as the runner of the language (the selector table of its entry). Under the TypeScript entry, `--config` is unreadable, so the list command of the runner decides.
- **Named files**: the file paths as operands; Rust: `--test <target>` ([cargo](https://doc.rust-lang.org/cargo/commands/cargo-test.html)).
- **2 workers**: the worker flag of the runner, as the language entry names it.
- **Free port**: each exposed container port gets a random host port; read it with `getMappedPort` ([TypeScript](https://node.testcontainers.org/features/containers/)), `get_exposed_port` ([Python](https://testcontainers-python.readthedocs.io/en/latest/core/README.html)) or `get_host_port_ipv4` ([Rust](https://docs.rs/testcontainers/latest/testcontainers/core/struct.ContainerAsync.html)). The service under test listens on port 0.
- **Executed test**: the output of the runner, as the language entry names it.
- **Collects**: the config of the runner.

## Pact

- **Command**: the runner of the language. TypeScript: `npx vitest run --config vitest.contract.config.ts` with `include: ['tests/contract/**/*.contract.ts']` ([config](https://vitest.dev/config/include)), `npx jest --config jest.contract.config.js` with `testMatch: ['**/tests/contract/**/*.contract.ts']` ([Jest](https://jestjs.io/docs/cli)), or `node --test "tests/contract/**/*.contract.ts"` ([node](https://nodejs.org/api/test.html)). Python: `pytest tests/contract`, or in a `unittest` repo `python -m unittest discover -s tests/contract`, with the prefix of the default command ([unittest](https://docs.python.org/3/library/unittest.html)). Rust: see "Ignored tests in Rust" for a large test and for a medium `contract` test that needs a service, else `cargo test --test <target>` ([cargo](https://doc.rust-lang.org/cargo/commands/cargo-test.html)).
- **Selects files**: as the runner of the language.
- **Named files**: as the runner of the language.
- **2 workers**: the worker flag of the runner.
- **Free port**: the mock server takes a free port by default ([TypeScript](https://docs.pact.io/implementation_guides/javascript/docs/consumer), [Python](https://pact-foundation.github.io/pact-python/consumer/), [Rust](https://github.com/pact-foundation/pact-reference/blob/master/rust/pact_consumer/src/mock_server/http_mock_server.rs)). The test takes the URL from the mock server.
- **Executed test**: the output of the runner. A consumer test also writes a pact file ([TypeScript](https://docs.pact.io/implementation_guides/javascript/docs/consumer), [Python](https://pact-foundation.github.io/pact-python/consumer/), [Rust](https://github.com/pact-foundation/pact-reference/blob/master/rust/pact_consumer/README.md)). A provider test verifies local pact files ([Python](https://pact-foundation.github.io/pact-python/provider/)).
- **Collects**: the config of the runner.

## Schemathesis

Setup records two `contract` groups of the size `medium`: one runs Schemathesis against the local service, with service keys; the other runs oasdiff. Count the two tools as one.

- **Command**: `schemathesis run <openapi document> --url <address of the local service>` ([CLI](https://schemathesis.readthedocs.io/en/stable/reference/cli/)).
- **Selects files**: none: the operand is the document. Filters such as `--include-path-regex` select operations ([CLI](https://schemathesis.readthedocs.io/en/stable/reference/cli/)).
- **Named files**: none: there is no test file.
- **2 workers**: `--workers 2` ([CLI](https://schemathesis.readthedocs.io/en/stable/reference/cli/)).
- **Free port**: none of its own: the address is the one of the service that `start` brings up.
- **Executed test**: the summary of the run. Exit code 0 is a pass, 1 is a failure and 2 means that nothing was tested or the run could not start ([CI](https://schemathesis.readthedocs.io/en/stable/guides/cicd/)).
- **Collects**: no test files; it reads `schemathesis.toml` of the current folder or above ([CLI](https://schemathesis.readthedocs.io/en/stable/reference/cli/)).

A run whose answers are mostly 4xx can pass. `fail-on` under `[warnings]` in `schemathesis.toml` makes chosen warnings fail the run, for example `fail-on = ["missing_auth", "missing_test_data", "validation_mismatch"]` ([configuration](https://schemathesis.readthedocs.io/en/stable/reference/configuration/)). Name this to the user; setup does not add the file.

## oasdiff

- **Command**: `oasdiff breaking --fail-on ERR origin/<default branch>:<document> <document>` ([git revisions](https://github.com/oasdiff/oasdiff/blob/main/docs/GIT-REVISION.md)). The flag is needed: without it the exit code does not show a breaking change ([breaking changes](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)).
- **Selects files**: none: the two operands are documents.
- **Named files**: none: there is no test file.
- **2 workers**: none: it has no worker flag ([oasdiff](https://github.com/oasdiff/oasdiff)).
- **Free port**: none: it needs no service.
- **Executed test**: exit code 0 with no breaking change, 1 with one ([breaking changes](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)).
- **Collects**: no test files.

## k6

- **Command**: `k6 run`, recorded with no script ([running](https://grafana.com/docs/k6/latest/get-started/running-k6/)).
- **Selects files**: k6 takes one script and collects no files ([running](https://grafana.com/docs/k6/latest/get-started/running-k6/)). So a group command with no script (`k6 run`, with or without flags) selects each file at the recorded `load` pattern, else at the default path `tests/load/<stem>.js`. With a script, it selects each script in the folder of that script and below.
- **Named files**: one script in the command, in place of a recorded one. Each script is one run.
- **2 workers**: none: k6 has no worker flag ([options](https://grafana.com/docs/k6/latest/using-k6/k6-options/reference/)).
- **Free port**: the script reads the address of the service from `__ENV`, set with `-e NAME=value` ([variables](https://grafana.com/docs/k6/latest/using-k6/environment-variables/)).
- **Executed test**: the summary shows at least one iteration ([summary](https://grafana.com/docs/k6/latest/results-output/end-of-test/)). A crossed threshold gives a non-zero exit code ([thresholds](https://grafana.com/docs/k6/latest/using-k6/thresholds/)).
- **Collects**: no files; the command names the script.

For `ASSERT-01`, a threshold or a check is an assertion of a k6 script.

**A run of write**:

- `--vus 2 --duration 10s` sets the virtual users and the duration. A command-line flag has precedence over the script ([options](https://grafana.com/docs/k6/latest/using-k6/k6-options/how-to/)). These flags can replace the scenarios of the script with a `default` scenario ([reference](https://grafana.com/docs/k6/latest/using-k6/k6-options/reference/)), so a script that write creates exports a `default` function and records no `scenarios`.
- `--duration` is how long k6 starts new iterations. An iteration in flight can end up to 30 s later, the default `gracefulStop` of a scenario ([graceful stop](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/graceful-stop/)). `k6 run` has no flag that changes it ([options](https://grafana.com/docs/k6/latest/using-k6/k6-options/reference/)).
- For the CPU limit, start k6 under `taskset -c 0,1` on Linux ([taskset](https://man7.org/linux/man-pages/man1/taskset.1.html)): `taskset -c 0,1 k6 run --vus 2 --duration 10s <script>`. When the system has no `taskset`, or it cannot set the two cores, no limit is available.

## Cypress

A repo that has Cypress keeps it. Setup does not propose it.

- **Command**: `npx cypress run` ([CLI](https://docs.cypress.io/app/references/command-line)).
- **Selects files**: `--spec` and `--project` are readable. A tag (`--tag`) labels a recorded run and selects nothing ([CLI](https://docs.cypress.io/app/references/command-line)).
- **Named files**: `npx cypress run --spec <files>`, separated by commas. Cypress runs only files that `specPattern` also matches ([configuration](https://docs.cypress.io/app/references/configuration)).
- **2 workers**: `--workers 2`, from Cypress 16.7.0; an older version has no flag for it ([CLI](https://docs.cypress.io/app/references/command-line), [changelog](https://docs.cypress.io/app/references/changelog)).
- **Free port**: the config or the variable `CYPRESS_baseUrl` gives the address of the server ([configuration](https://docs.cypress.io/app/references/configuration)).
- **Executed test**: the default `spec` reporter names each test ([reporters](https://docs.cypress.io/app/tooling/reporters)).
- **Collects**: `specPattern`, by default `cypress/e2e/**/*.cy.{js,jsx,ts,tsx}` ([configuration](https://docs.cypress.io/app/references/configuration)).

## Review how-to

### LRG-01

**How to check**

- List each large test in scope ("Sizes of the added kinds" in [general.md](general.md)).
- For what a command with no selector collects, see "The default command".
- The `Where` cell holds the `file:line` of the test case and of the command that also runs it.

### LRG-02

**How to check**

- **k6**: read the script, the modules that it imports and the group command. A threshold is in `options.thresholds`, or in the JSON file that `--config` names ([options](https://grafana.com/docs/k6/latest/using-k6/k6-options/how-to/)). A crossed threshold gives a non-zero exit code ([thresholds](https://grafana.com/docs/k6/latest/using-k6/thresholds/)). `--no-thresholds` runs none ([options](https://grafana.com/docs/k6/latest/using-k6/k6-options/reference/)). A failed check alone does not change the exit status ([checks](https://grafana.com/docs/k6/latest/using-k6/checks/)). `exec.test.abort()` and `exec.test.fail()` are other failing exits ([execution](https://grafana.com/docs/k6/latest/javascript-api/k6-execution/)).
- **Pact, TypeScript**: `new Verifier(options).verifyProvider()` returns a promise ([pact-js](https://docs.pact.io/implementation_guides/javascript/docs/provider)). The test returns or awaits it ([Jest](https://jestjs.io/docs/asynchronous)). Under `node --test`, a rejection that arrives after the test case ended still fails the run ([node](https://nodejs.org/api/test.html#extraneous-asynchronous-activity)), so a missing `await` alone does not hide the result there. A `catch` that does not throw again hides it.
- **Pact, Python**: `verify()` of a `Verifier` raises `RuntimeError` when the verification fails ([source](https://github.com/pact-foundation/pact-python/blob/main/pact-python-ffi/src/pact_ffi/__init__.py), [exit values](https://github.com/pact-foundation/pact-reference/blob/master/rust/pact_ffi/src/verifier/handle.rs)). An `except` block that swallows it hides the result.
- **Pact, Rust**: `verify_provider` returns `Ok(false)` for a failed verification, and `verify_provider_async` returns `Ok` with `result: false` ([source](https://github.com/pact-foundation/pact-reference/blob/master/rust/pact_verifier/src/lib.rs)). The test asserts that value. `unwrap` or `?` alone does not check it.
- **No pact**: a provider test with no pact source verifies nothing. The sources are, for example, `pactUrls` or a broker ([pact-js](https://docs.pact.io/implementation_guides/javascript/docs/provider)), and `add_source` or `broker_source` ([pact-python](https://pact-foundation.github.io/pact-python/provider/)).
- **Group command**: `|| true` and `; true` give the exit status of the last command that ran, and a pipe gives the status of its rightmost command ([shell](https://pubs.opengroup.org/onlinepubs/9799919799/utilities/V3_chap02.html)). So each one can hide a failed test. A pipe with `pipefail` set keeps the failure.
- The `Where` cell holds the `file:line` of the script or the test, or of the group command.

# Research: end-to-end tools for Rust, TypeScript and Python (issue 1269, map 1268)

Date of research: 2026-12-22. Public repo: generic content only.

Labels: FACT (with source number from the Sources list), INFERENCE (reasoned from facts), UNTESTED (not run here, or not found in the page read). Size and group terms follow `skills/testing/general.md`: a large test has no time limit and lives only in its own group; a medium test uses local I/O and loopback only, at most `medium_ms`; `RUN-01` forbids hiding a flaky test with a retry; `RUN-02` forbids fixed sleeps at every size. Earlier research in `docs/research/testing-typescript.md` and `testing-rust.md` is not repeated. [51]

Tool versions the docs describe: Playwright docs 1.66 (release notes list 1.66 as newest; no date shown) [10]; `pytest-playwright` 0.10.0, Python >= 3.10, uploaded 2026-10-08 [12]; Cypress 16.6.0, 2026-12-15 [24]; `testcontainers` (Python) 4.15.0, Python >= 3.10, 2026-07-24 [33]; `testcontainers` (Rust) 0.29.2, updated 2026-12-12 [34][38]; `testcontainers` (Node) docs, version not shown (repo needs Node >= 22.22) [39]. Docker Compose docs: current docs.docker.com reference. [41][42]

## Key findings

1. Playwright is the only browser tool with a runner for two of the three languages (Node/TypeScript and Python). Its page lists Node, Python, Java and .NET and no Rust binding. FACT [11] For Rust, no first-party browser runner was found. UNTESTED for third-party WebDriver crates.
2. Playwright and Cypress both isolate each test with a fresh browser state. Playwright makes a new browser context per test ("fast and cheap"); Cypress clears cookies, `localStorage` and `sessionStorage` and visits `about:blank` before each test, but not IndexedDB. FACT [15][18]
3. Cypress parallel runs need `--record` and Cypress Cloud ("Running tests in parallel requires you to pass the `--record` flag"). Playwright parallel and sharding need no paid service. Cypress Starter plan is free with 500 test results per month. FACT [19][27][1][9]
4. Both tools wait without sleeps: Playwright checks actionability before each action and its `expect` retries up to 5 s; Cypress retries queries and assertions up to 4 s (`defaultCommandTimeout`). Both docs discourage fixed waits. FACT [4][16][21][22]
5. Retries are off by default in both. Playwright reports a pass-after-retry as `flaky` and has `--fail-on-flaky-tests`; Cypress shows retried attempts and flags them as Flaky only in Cypress Cloud. FACT [2][8][17] This matters for `RUN-01`: Playwright can keep retries while failing the run on a flaky result.
6. For a running service, all three languages have a Testcontainers library (random host ports, wait strategies, automatic cleanup). The Node and Python docs read show Ryuk-based cleanup; the Rust page read shows cleanup on `Drop` only. FACT [29][31][32][35]
7. A server started inside the test on port 0 avoids port clashes and needs no Docker. Shown for Rust (axum example) and Node (`listen(0)`). FACT [40][49]
8. Python under `pytest-xdist` runs a session-scoped fixture once per worker, so a container fixture starts once per worker unless a lock file is used. FACT [44]

## Comparison: browser tools

| Topic | Playwright (Node/TS) | Playwright Python (`pytest-playwright`) | Cypress |
|---|---|---|---|
| Licence | Apache-2.0 [11] | Apache-2.0 [12] | MIT; Cypress Cloud is a separate paid service with a free Starter plan [23][27] |
| Isolation | New browser context per test, "incognito-like" [15] | New `context` and `page` per test (function scope) [5] | Cookies and web storage cleared before each test; IndexedDB is not cleared; `testIsolation` default true [18][20] |
| Parallel | Files in parallel, tests in one file in order; `fullyParallel: true` for all; workers default 50% of cores [1][8] | `pytest-xdist` (`--numprocesses auto`); docs warn "If set too high, you may notice unexpected behavior" [5] | File-based, load-balanced by Cloud, needs `--record`; run order not guaranteed [19] |
| Waiting | Actionability checks (visible, stable, enabled, receives events, editable); web-first `expect` [3][4] | `expect(...)` retries; default 5 s; `expect.set_options(timeout=...)` [16] | Queries and assertions retry, actions run once; 4 s default; "almost never need `cy.wait()` for an arbitrary amount of time" [21][22][20] |
| Retries | Default none; `retries` in config, project, or `describe`; list form with error-message condition (1.66); `retryStrategy` `deferred` or `isolated` [2][10] | Retries not covered on the pytest-playwright page read. UNTESTED (a separate pytest plugin would be needed) [5] | Default 0 for run and open mode; `retries: {runMode, openMode}`; per-test config; failures in `before`/`after` hooks are not retried [17][20] |
| Flaky reporting | `passed` / `flaky` / `failed`; `--fail-on-flaky-tests`; `failOnFlakyTests` since 1.52 [2][8][10] | Not covered. UNTESTED | Cypress Cloud Flaky filter and badge; CLI shows failed attempts [17] |
| Selection | File regexp argument; `-g` / `-G` title regexp; `--only-changed [ref]`; `--last-failed`; `--list`; tags via `@tag` plus `--grep` [8][13] | pytest selection (`-k`, `-m`, paths). The plugin page does not list it; pytest basics only. UNTESTED for the plugin | `--spec` glob (must match `specPattern`); `--tag` only labels recorded runs; no grep, changed-files or shard option in the CLI page [25] |
| Sharding | `--shard=x/y`, blob reports and `merge-reports`; balanced best with `fullyParallel` [8][9] | Not covered; use xdist or split paths. UNTESTED | Cloud `--parallel`; no `--shard` documented [19][25] |
| File name default | `**/*.@(spec\|test).?(c\|m)[jt]s?(x)` [6] | pytest default `test_*.py` and `*_test.py` [45] | e2e `cypress/e2e/**/*.cy.{js,jsx,ts,tsx}`; component `**/*.cy.{js,jsx,ts,tsx}` [20] |
| Start the server | `webServer`: `command`, `url` readiness (2xx, 3xx, 400-403), `timeout` default 60 s, `reuseExistingServer`, `wait` regex on output, SIGKILL on end unless `gracefulShutdown` [7] | No built-in server start; `--base-url` option [5] | No built-in start; docs advise start-server-and-test or wait-on, and warn against `npm start &` with fixed waits [26][22] |
| Artifacts | Trace viewer advised for CI; trace on first retry; `on` for every test "very performance heavy" [3] | `--tracing`, `--video`, `--screenshot` take `on`, `off`, retain/only-on-failure; `--output` default `test-results` [5] | Test Replay in Cloud [23] |
| Browsers | Chromium, Firefox, WebKit [11] | Same, `--browser` repeatable [5] | chrome, chromium, edge, firefox (Electron deprecated) [25] |

Notes:
- Playwright runs retries as soon as possible by default, and a serial group is retried as a unit; serial mode is "not recommended". FACT [1][2]
- Playwright worker index and parallel index let tests pick per-worker data (the docs show one database user per worker). The docs read do not mention ports. FACT [1]
- Playwright's `request` fixture tests an HTTP API with no browser and shares `baseURL`; `page.request` shares browser cookies, `playwright.request.newContext()` does not. FACT [14] INFERENCE: one tool can cover the browser case and the HTTP-API case in TypeScript.
- Cypress on isolation: turning `testIsolation` off "can speed up" tests but lets state leak. Setup by API rather than the UI is advised; cleanup in `after` hooks is discouraged because it may not run. FACT [18][22]

## Comparison: tests against a running service

| Topic | TypeScript | Python | Rust |
|---|---|---|---|
| Container library | `testcontainers` (MIT) [39] | `testcontainers` 4.15.0, Apache-2.0 [33] | `testcontainers` 0.29.2, MIT OR Apache-2.0 [38] |
| Start | `GenericContainer` / `DockerComposeEnvironment(...).up()` [29][30] | `with DockerContainer(...)`; `DockerCompose` [31][32] | `AsyncRunner` (with `#[tokio::test]`) or `blocking` feature [37][34] |
| Readiness | Default: image health check if defined, else wait up to 60 s for mapped ports. Also log, HTTP (200 by default), health check, shell command, composite; `withStartupTimeout` [28] | `waiting_for(strategy)`; `DockerCompose(wait=...)` waits for compose health checks; `wait_for(url, timeout=120)` checks only that a connection works [31][32] | `WaitFor`: `Log`, `Healthcheck`, `Http` (feature `http_wait_plain`), `Exit`, `Duration`, `Nothing` [36] |
| Ports | Random free host port per exposed port; `getMappedPort`; fixed ports "not recommended" [29] | `with_exposed_ports` then `get_exposed_port`; port "automatically assigned"; `with_bind_ports` for fixed [31][32] | `with_exposed_port(6379.tcp())`; `get_host_port_ipv4` maps an exposed port; `get_host` [37][35] |
| Cleanup | Ryuk on abnormal exit; `stop`; `TESTCONTAINERS_RYUK_DISABLED`; compose stacks registered with Ryuk [29][30] | `stop(force=True, delete_volume=True)`; Ryuk env variables listed [31][32] | Removed on `Drop` (uses `block_on`); `TESTCONTAINERS_COMMAND=keep` stops removal [34][35] |
| Parallel safety | Random ports avoid clashes "when running tests quickly or in parallel"; compose `withProjectName` [29][30] | `xdist` session fixture runs once per worker unless a file lock is used; `worker_id` fixture [44] | Docs say integration tests can run in parallel because each sets up its own environment [34] |
| In-process server | `server.listen(0)` then `server.address().port` after `listening` [49] | Not researched. UNTESTED | axum example: `TcpListener::bind("0.0.0.0:0")`, `local_addr()`, `tokio::spawn(axum::serve(...))` [40] |
| Test file location | Per runner (Playwright default above, Vitest see earlier research) [6][51] | `test_*.py` [45] | `tests/*.rs`, each file a separate crate; `cargo test --test <name>`; shared helper in `tests/common/mod.rs`; a binary-only crate cannot be tested from `tests/` [46][47] |
| One-time setup | Vitest `globalSetup` runs once before workers; pass a value with `provide`/`inject`; teardown after all files [48] | pytest yield fixtures, one state change per fixture for safe teardown [43] | Per test or a shared static. UNTESTED |

Docker Compose facts (all languages):
- `docker compose up --wait` waits for services to be running or healthy; `--wait-timeout` bounds it. FACT [41]
- `depends_on` has the conditions `service_started`, `service_healthy`, `service_completed_successfully`. FACT [42]
- Healthcheck keys: `test`, `interval`, `timeout`, `retries`, `start_period`; defaults are those of the Dockerfile `HEALTHCHECK`. FACT [42]
- A port with only the container port gets any free host port. FACT [42]
- A `container_name` in the file prevents scaling past one container. FACT [42] INFERENCE: a fixed `container_name` also blocks two parallel stacks of one file.
- `-p` project name and `down -v` were not on the pages read. UNTESTED

## What makes these tests flaky, and what the docs advise

- Fixed waits. Playwright: `isVisible()` "won't wait a single second"; use web-first assertions. Cypress: "almost never need `cy.wait()` for an arbitrary amount of time"; wait on a route alias. Compose and Cypress advise a readiness URL, not a sleep. FACT [3][22][26] Matches `RUN-02`.
- Fixed duration wait inside a library. Testcontainers Rust has `WaitFor::Duration`, a fixed-length wait. FACT [36] INFERENCE: avoid it; use `Log`, `Http` or `Healthcheck`.
- Shared state. Playwright: "Each test should be completely isolated". Cypress: tests must "run independently from one another and still pass"; add `.only` to check. Server-side data is not reset by either tool; control the data (Playwright) or reset it in `beforeEach` through an API task (Cypress). FACT [3][18][22]
- Retry hides flakiness. Playwright separates `flaky` from `passed` and can fail the run with `--fail-on-flaky-tests`. Cypress retries show only in the log or in Cloud. FACT [2][8][17] See `RUN-01`.
- Third parties and uncontrolled pages. Both tools say to test only what you control and to mock the rest (Playwright Network API, Cypress `cy.request`). Cookie banners and overlays break tests. FACT [3][22]
- Animation and overlays. Playwright's stable and receives-events checks exist for this; `force` skips them. FACT [4]
- Readiness. A server that is "up" is not ready: Cypress warns there is "no guarantee the server is ready" after `npm start &`. FACT [26]
- Fixed ports and shared temp files. Random ports are the Testcontainers answer; the Google testing blog comments name shared `/tmp` files. FACT [29] and comment-level source [50]
- Size. A Google author reply says larger tests are more flaky ("not so surprising"); the post body was not readable, so no numbers are given. UNTESTED for numbers [50]
- Order. Cypress run order is "not guaranteed" when parallel. FACT [19] INFERENCE: tests must not depend on order.
- CI cost and resources. Playwright advises Linux on CI, only needed browsers, sharding, and traces on first retry. FACT [3]

## Recommended defaults

1. Browser, TypeScript: Playwright Test. Setup: `fullyParallel: true`, `retries: 0` (or retries with `failOnFlakyTests: true`), `forbidOnly` on CI, `webServer` with `url` and `reuseExistingServer: !process.env.CI`, tag with `@tag` and select with `--grep`. Cost: needs browser downloads and Linux dependencies; one `webServer` is shared by all workers, so data must be isolated per worker or per test (INFERENCE from [1][7]). Group command example: `npx playwright test --grep @e2e`. Default file pattern from [6]; a repo can set `testMatch` to separate e2e from unit files (INFERENCE).
2. Browser, Python: `pytest-playwright` with `pytest-xdist` (`--numprocesses` kept small; the docs warn about high values). Cost: no documented retries or sharding on the plugin page; start the service with a session fixture and pass `--base-url`. Selection with pytest markers needs `--strict-markers` (default `false`) to catch typos. FACT [45] for the marker defaults.
3. Browser, Rust: write the browser tests in a TypeScript or Python Playwright suite in a separate folder that targets the Rust service, started by `webServer` or a fixture. Cost: a second toolchain in the repo. INFERENCE from [11]; Rust WebDriver crates were not researched.
4. Cypress: choose only when the repo already uses it or the team wants its runner UI. Cost: parallel and flaky dashboards need Cypress Cloud (paid beyond 500 results per month); no documented grep, changed-files or shard option; no built-in server start (add start-server-and-test or wait-on). FACT [19][25][26][27]
5. Service, TypeScript: for the service alone, start the app in-process on port 0 (Node `listen(0)`) and call it with Playwright `request` or `fetch`; add Testcontainers (health check or `Wait.forHttp`) for each real dependency, started once in Vitest `globalSetup` and passed with `provide`. Cost: Docker required; container start takes seconds, so these tests belong in a large group (INFERENCE from `general.md` limits and [28][48]).
6. Service, Python: `testcontainers` in session-scoped pytest yield fixtures, one state change per fixture, and a file lock under xdist to start the container once (FACT [43][44]). Cost: without the lock each xdist worker starts its own container (more memory, but parallel safe). Use `wait_for_logs`-style or health check strategies, not `wait_for(url)` alone, because that call only checks that a connection works. FACT [31][32]
7. Service, Rust: `testcontainers` with `AsyncRunner` in `tests/*.rs` (one crate per file; helpers in `tests/common/mod.rs`); the service under test is spawned on `127.0.0.1:0` with `tokio::spawn` and the address read from `local_addr()`. Wait with `WaitFor::Log` or `Healthcheck`, never `Duration`. Cost: each test file compiles as its own crate; a binary-only crate needs logic moved to `src/lib.rs`. FACT [40][46]
8. Whole stacks: `docker compose up --wait` with healthchecks and `service_healthy`, no fixed `container_name`, container-only port mappings, and one project name per run. Cost: slower start than Testcontainers per dependency but one file for humans and CI. INFERENCE [41][42]; project-name behavior UNTESTED.
9. Flaky policy: no retry by default. If a known outside cause forces retries, use Playwright `--fail-on-flaky-tests`; Cypress has no equivalent in the pages read. FACT [8][17]

## Gaps

- No Rust browser tool was found or researched beyond the Playwright page listing. Third-party Rust WebDriver crates are UNTESTED.
- Python retries (for example `pytest-rerunfailures`) and the Python plugin selection options were not read from primary sources.
- Cypress file `--spec` and the Cloud limits were read; the Cloud plan page may change. The tag-grep plugin for Cypress is not core and was not researched.
- The Rust Testcontainers site (rust.testcontainers.org) and the Python readthedocs waiting pages timed out; Rust waiting was read from docs.rs only, and Ryuk behavior in Rust is not confirmed. UNTESTED
- Python Testcontainers `wait_for_logs` parameters and fixture examples were not shown on the pages read.
- Node Testcontainers: the npm page timed out; the Node version was not found.
- Google's flaky-test posts: only the comment threads were returned, so rates by test size are not given.
- Docker Compose `-p`, `down -v`, and healthcheck defaults were not on the pages read.
- Playwright `waitForTimeout` discouragement text and Python in-process server start (uvicorn, ASGI client) were not read.
- No tool was run; every statement is from documentation.

## Sources

1. https://playwright.dev/docs/test-parallel
2. https://playwright.dev/docs/test-retries
3. https://playwright.dev/docs/best-practices
4. https://playwright.dev/docs/actionability
5. https://playwright.dev/python/docs/test-runners
6. https://playwright.dev/docs/test-configuration
7. https://playwright.dev/docs/test-webserver
8. https://playwright.dev/docs/test-cli
9. https://playwright.dev/docs/test-sharding
10. https://playwright.dev/docs/release-notes (first 100000 of 217709 characters read)
11. https://github.com/microsoft/playwright
12. https://pypi.org/pypi/pytest-playwright/json
13. https://playwright.dev/docs/test-annotations
14. https://playwright.dev/docs/api-testing
15. https://playwright.dev/docs/browser-contexts
16. https://playwright.dev/python/docs/test-assertions
17. https://docs.cypress.io/app/guides/test-retries
18. https://docs.cypress.io/app/core-concepts/test-isolation
19. https://docs.cypress.io/app/guides/parallelization
20. https://docs.cypress.io/app/references/configuration
21. https://docs.cypress.io/app/core-concepts/retry-ability
22. https://docs.cypress.io/app/references/best-practices
23. https://github.com/cypress-io/cypress
24. https://docs.cypress.io/app/references/changelog (top entry only)
25. https://docs.cypress.io/app/references/command-line
26. https://docs.cypress.io/app/continuous-integration/overview
27. https://www.cypress.io/pricing
28. https://node.testcontainers.org/features/wait-strategies/
29. https://node.testcontainers.org/features/containers/
30. https://node.testcontainers.org/features/compose/
31. https://testcontainers-python.readthedocs.io/en/latest/core/README.html
32. https://testcontainers-python.readthedocs.io/en/latest/
33. https://pypi.org/pypi/testcontainers/json
34. https://docs.rs/testcontainers/latest/testcontainers/
35. https://docs.rs/testcontainers/latest/testcontainers/core/struct.ContainerAsync.html
36. https://docs.rs/testcontainers/latest/testcontainers/core/wait/enum.WaitFor.html
37. https://raw.githubusercontent.com/testcontainers/testcontainers-rs/main/README.md
38. https://crates.io/api/v1/crates/testcontainers
39. https://raw.githubusercontent.com/testcontainers/testcontainers-node/main/package.json
40. https://raw.githubusercontent.com/tokio-rs/axum/main/examples/testing/src/main.rs
41. https://docs.docker.com/reference/cli/docker/compose/up/
42. https://docs.docker.com/reference/compose-file/workload-spec/ (read through the services page link) and https://docs.docker.com/reference/compose-file/services/
43. https://raw.githubusercontent.com/pytest-dev/pytest/main/doc/en/how-to/fixtures.rst
44. https://raw.githubusercontent.com/pytest-dev/pytest-xdist/master/docs/how-to.rst
45. https://raw.githubusercontent.com/pytest-dev/pytest/main/doc/en/reference/reference.rst (last 9444 characters not read)
46. https://doc.rust-lang.org/book/ch11-03-test-organization.html
47. https://doc.rust-lang.org/cargo/guide/project-layout.html
48. https://vitest.dev/config/globalsetup
49. https://nodejs.org/api/net.html
50. https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html and https://testing.googleblog.com/2017/04/where-do-our-flaky-tests-come-from.html (comments only)
51. `docs/research/testing-typescript.md`, `testing-rust.md`, `skills/testing/general.md` in this repo

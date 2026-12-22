# Research: contract and load test tools for Rust, TypeScript, Python (issue 1270, map 1268)

Date of research: 2026-12-22. Public repo: generic content only.

Labels: FACT (with source number from the Sources list), INFERENCE (reasoned from facts), UNTESTED (not run, or not read in the docs). No tool was run on this machine; every statement comes from docs, repository pages or registry metadata.

Versions seen: k6 v2.4.0 (2026-11-12) [1]; Locust 2.48.0 [2]; Artillery 2.0.34 (2026-08-14) [3]; Schemathesis 4.36.5 [4]; oasdiff (no version shown) [5]; Prism (no version shown) [6]; pact-js v17.1.6 (2026-12-22) [7]; pact-python 4.3.0 [8]; Rust `pact_consumer` 1.4.12 [9]; Criterion (no version shown; repo moved) [10]. Several doc pages are older than the current releases (see Gaps).

Terms from `skills/testing/general.md`: size small, medium, large; a large test lives only in its own group; real network is RUN-03 outside loopback; a retry that hides a flaky test is RUN-01.

## Key findings

1. Pact proves that a consumer and a provider agree on example request/response pairs (HTTP) or messages, each side tested alone. It does not prove the provider's whole API. FACT [11]
2. A Pact Broker is optional. Pact files can be passed as local files or build artifacts. Without a broker you write your own code for deploy checks, verification triggers, versioning and pending pacts. FACT [12][13]
3. Schema checks prove a different thing: that a provider matches its OpenAPI document (Schemathesis, Prism proxy) or that a new spec version does not break old clients (oasdiff). They need no consumer code. Schemathesis needs a live API. FACT [4][5][6]
4. k6 gives the clearest pass/fail contract: `thresholds` in the script, exit code 99 when a threshold fails; `checks` do not change the exit code. Licence AGPL-3.0. FACT [1][14][15][26]
5. Locust (MIT, Python) and Artillery (MPL-2.0, YAML plus Node) can also gate a CI run, but by different means: Locust through a Python listener that sets the exit code, Artillery through the `ensure` plugin. FACT [16][17][27][28]
6. Micro benchmarks (Criterion, Divan, pytest-benchmark, Vitest bench) are not load tests. Criterion's own FAQ says not to rely on its results in cloud CI. FACT [18]
7. A smoke test is a size of load test in the k6 docs (minimal load, short, "Start with a smoke test"), not a separate tool. A post-deploy smoke check is therefore a small k6 run or a small end-to-end run. FACT [19] / INFERENCE for "post-deploy"

## Comparison: contract tests

| | Pact (consumer-driven) | OpenAPI provider check (Schemathesis) | OpenAPI validation proxy (Prism) | OpenAPI diff (oasdiff) |
|---|---|---|---|---|
| Proves | Provider answers the examples that consumers wrote; each consumer's needs only [11] | Live API responses match the schema; inputs generated from it [4] | Differences between an implementation and its OpenAPI document, on traffic sent through it [6] | Which spec changes break existing clients [5] |
| Needs to run locally | Consumer test with a mock server; provider test against a running provider and pact files [20] | A running API URL and the schema [4][21] | Node.js 18.20.1+, the spec, a target URL [6] | Two spec files, no running service [5] |
| Broker | Optional [12] | None | None | None |
| Licence | MIT (pact-js, pact-python, pact-reference) [7][8][22] | MIT [4] | Apache-2.0 [6] | Apache-2.0 [5] |
| Exit code | Test runner's own; verifier CLI not read (UNTESTED) | 0 pass; 1 check failed or a `fail-on` warning fired; 2 could not run or tested nothing; 130 interrupted [21] | Not read (UNTESTED) | `--fail-on ERR` exits 1 on an error; `--fail-on WARN` on error or warning [23] |

Per language, Pact:

- TypeScript: `@pact-foundation/pact`, class `PactV3`, test body in `executeTest`, provider check with `Verifier` and local pact files; supports spec 2, 3, 4 on 10.x/11.x; docs say Node 16+ as of v12. FACT [20] (the docs page is older than v17.1.6; current Node range UNTESTED)
- Python: `pact-python` 4.3.0, MIT, `requires_python >=3.11`. FACT [8] The docs.pact.io guide still says spec v2 with a beta v3 interface and a Ruby standalone wrapper; this conflicts with the version in the registry. FACT [24] / INFERENCE: that guide is stale.
- Rust: crates `pact_consumer`, `pact_verifier`, `pact_verifier_cli`, `pact_models`, `pact_matching`; V3 and V4 specs; licence of `pact_consumer` is MIT AND Apache-2.0. FACT [9][25] The Rust core (pact-reference) is also the FFI layer that other languages use. FACT [22]
- The broker image is `pactfoundation/pact-broker`; `pact-broker can-i-deploy` answers whether a version is compatible with its counterparts before a deploy. FACT [12] Broker licence not stated on that page. UNTESTED
- Size under `general.md`: a consumer test uses a local mock server (loopback) and a provider check uses a local provider, so both are medium. INFERENCE. A check against a remote staging API is real network, so large. INFERENCE

## Comparison: load tests

| | k6 | Locust | Artillery |
|---|---|---|---|
| Version | v2.4.0 [1] | 2.48.0, `requires_python >=3.11` [2] | 2.0.34 [3] |
| Licence | AGPL-3.0 [26] | MIT [27] | MPL-2.0; some Azure modules BSL [28] |
| Script language | JavaScript (Go core); "partial TypeScript support" [26][29] | Python [27] | YAML, with Node for custom code [30] |
| Pass/fail | `options.thresholds`, for example `http_req_duration: ['p(95)<200']`; `abortOnFail` and `delayAbortEval` stop early [14] | A listener sets `environment.process_exit_code`; the docs example checks failure ratio, average and p95 [16] | `ensure` plugin: `thresholds` (less-than), `conditions` (expressions), `maxErrorRate` (legacy) [17] |
| Exit codes | 0 pass; 99 thresholds failed; 107 script exception; 104 invalid config; 110 marked as failed [14][15] | 1 if any sample failed, set with `--exit-code-on-error` [16][31] | Non-zero when a strict check fails; a check on an unknown metric fails [17]. The `run` page gives no exit code. UNTESTED |
| Short local run | `k6 run --vus N --duration 10s script.js`; `--iterations` default 1 [32] | `locust --headless -u N -r R -t 30s` [16][31] | `artillery run file.yml`; a phase has `duration`, `arrivalRate`, `rampTo` [30][33] |
| Install | apt/dnf repo, Docker `grafana/k6`, binary [34] | `pip` | npm (page shows no command) UNTESTED [30] |

CPU control of the load generator (this machine is shared):

- k6 "is heavily multi-threaded, and will effectively utilize all available CPU cores". Keep at least 20 percent idle cycles; at 100 percent CPU the measured response times look larger than they are. FACT [35]
- k6 memory is about 1 to 5 MB per VU for simple tests; `discardResponseBodies: true` cuts memory. FACT [35]
- The k6 docs read give no option to cap cores (GOMAXPROCS not found). UNTESTED. INFERENCE: cap with an OS limit (cgroup, `taskset`, `nice`) or by setting few VUs.
- Locust runs one process per core at most: a Python process cannot use more than one core. `--processes N` forks workers (not on Windows; experimental); `--processes -1` uses all logical cores. Without `--processes` a run uses one core. It logs a warning near CPU exhaustion. FACT [36][31] INFERENCE: Locust is the easiest to keep to 2 cores.
- Artillery: no CPU guidance read. UNTESTED

## Comparison: micro benchmarks

| | Criterion (Rust) | Divan (Rust) | pytest-benchmark (Python) | Vitest bench / Tinybench (TS) |
|---|---|---|---|---|
| Licence | Apache-2.0 or MIT [10] | MIT or Apache-2.0 [37] | not read | not read |
| Gate | No pass/fail threshold described. Baselines: `--save-baseline` compares and overwrites; `--baseline` compares without overwriting [18][38] | None described. `cargo bench -- --test` or `cargo test --benches` runs each benchmark once without measuring [37][18] | `--benchmark-compare-fail EXPR`, for example `mean:5%`; exit code not documented [39] | `bench` fixture and `bench.compare(...)` in the Vitest features page; no gate seen [40] |
| CI | "You probably shouldn't (or, if you do, don't rely on the results)"; cloud CI virtualization adds noise; suggests Iai (instruction counts) [18] | Smoke only | `--benchmark-disable` runs each function once with no stats [39] | UNTESTED |
| Status | Development moved to a new organization; the old repo is not the place for new issues [10] | Active (not dated) | not read | not read |

INFERENCE: for `general.md`, a benchmark is not a small or medium test. A run that checks only "the benchmark does not panic" (`cargo test --benches`, `--benchmark-disable`) can sit in a medium group, because it measures nothing and so cannot be flaky on timing.

## Smoke test after a deploy

- k6 test types: smoke, average-load, stress, soak, spike, breakpoint. Smoke test: "validate that your script works and that the system performs adequately under minimal load"; low VUs; seconds to minutes; "Start with a smoke test." FACT [19]
- So in the k6 view a smoke test is the smallest load test, not its own kind. FACT [19]
- No source read defines a "post-deploy smoke test". INFERENCE: it is the same thing run against a deployed URL: a short k6 run with thresholds (latency and error rate), or an end-to-end request check. The deploy rules belong to `cicd-pipelines`.
- Under `general.md` it is large (real network, deployed service) and lives in its own group, not in the small or medium groups. INFERENCE
- Pact's `can-i-deploy` is a different gate: it checks stored contract results, not the live system. FACT [12]

## Recommended defaults, with cost

1. Contract between services you own, with several consumers or teams: Pact in the language of each side, local pact files first. Cost: a consumer test per consumer, provider states to write, and, when you want `can-i-deploy` and pending pacts, a broker to host (self-hosted, or the managed PactFlow). [11][12] INFERENCE on the "first" order.
2. Contract with one provider and an OpenAPI document: Schemathesis against a local provider, plus `oasdiff breaking --fail-on ERR` in the pull request. Cost: a running API in the job; Schemathesis can pass with mostly 4xx answers unless `fail-on` is set; a run that tests nothing exits 2 (check `operations.tested`). [21][23]
3. Load test, default: k6 with thresholds and a small VU count. Cost: AGPL-3.0 (read the terms if you embed or host it), JavaScript scripts (TypeScript only partly, bundle for npm packages), all cores used unless limited at the OS level. [26][29][35] Alternative when the team writes Python and CPU is tight: Locust (MIT, one core per process by default), cost: you write the listener for latency and failure-ratio thresholds yourself, because the built-in exit code only says that a sample failed. [16][36]
4. Micro benchmark: Criterion (or Divan) for Rust, pytest-benchmark for Python, Vitest `bench` for TypeScript, as a manual or scheduled run with a saved baseline, not a pass/fail gate in the pull request. Cost: no automatic regression failure on noisy CI. [18][39]
5. Post-deploy smoke test: a short k6 run with `http_req_failed` and p95 thresholds against the deployed URL, in its own large group. Cost: a second tool next to the unit runner; the alternative is an end-to-end request check in the language's own runner, which costs no new tool but gives no latency thresholds. INFERENCE

## Gaps

- Pact: the broker's licence, the verifier CLI exit codes, and the current Node range for pact-js v17 were not read. The docs.pact.io guides for Node and Python are older than the registry versions. UNTESTED
- k6: no documented core cap; which k6 version added TypeScript (page says "partial"); a list of thresholds on `dropped_iterations`. The options page was read only to character 100000.
- Artillery: exit code on the `run` page, install command, Node range, CPU guidance.
- Locust: Python range only through the registry (`>=3.11`); the "CPU above 90 percent" warning text was not found on the configuration page.
- Prism and oasdiff: version numbers; Prism's exit codes.
- Criterion: latest version, and the new organization's licence and release state; Iai and iai-callgrind were not read.
- Vitest bench and pytest-benchmark: licence, and an exit code for `--benchmark-compare-fail`.
- Nothing here was run, so every claim about behaviour is from the docs. Run times, noise levels and CPU use are UNTESTED.

## Sources

1. https://api.github.com/repos/grafana/k6/releases/latest (v2.4.0, 2026-11-12)
2. https://pypi.org/pypi/locust/json
3. https://api.github.com/repos/artilleryio/artillery/releases/latest (artillery-2.0.34)
4. https://github.com/schemathesis/schemathesis and https://pypi.org/pypi/schemathesis/json
5. https://github.com/oasdiff/oasdiff
6. https://github.com/stoplightio/prism
7. https://github.com/pact-foundation/pact-js and https://api.github.com/repos/pact-foundation/pact-js/releases/latest
8. https://pypi.org/pypi/pact-python/json and https://github.com/pact-foundation/pact-python
9. https://crates.io/api/v1/crates/pact_consumer
10. https://github.com/bheisler/criterion.rs
11. https://docs.pact.io/
12. https://docs.pact.io/pact_broker
13. https://docs.pact.io/pact_broker (same page: "Is it required?")
14. https://grafana.com/docs/k6/latest/using-k6/thresholds/
15. https://raw.githubusercontent.com/grafana/k6/master/errext/exitcodes/codes.go
16. https://docs.locust.io/en/stable/running-without-web-ui.html
17. https://www.artillery.io/docs/reference/extensions/ensure
18. https://bheisler.github.io/criterion.rs/book/faq.html
19. https://grafana.com/docs/k6/latest/testing-guides/test-types/
20. https://docs.pact.io/implementation_guides/javascript/readme
21. https://schemathesis.readthedocs.io/en/stable/guides/cicd/
22. https://github.com/pact-foundation/pact-reference
23. https://raw.githubusercontent.com/oasdiff/oasdiff/main/docs/BREAKING-CHANGES.md
24. https://docs.pact.io/implementation_guides/python
25. https://docs.pact.io/implementation_guides/rust
26. https://github.com/grafana/k6
27. https://github.com/locustio/locust
28. https://github.com/artilleryio/artillery
29. https://grafana.com/docs/k6/latest/using-k6/modules/
30. https://www.artillery.io/docs/get-started/first-test
31. https://docs.locust.io/en/stable/configuration.html
32. https://grafana.com/docs/k6/latest/using-k6/k6-options/reference/
33. https://www.artillery.io/docs/reference/cli/run
34. https://grafana.com/docs/k6/latest/set-up/install-k6/
35. https://grafana.com/docs/k6/latest/testing-guides/running-large-tests/
36. https://docs.locust.io/en/stable/running-distributed.html
37. https://github.com/nvzqz/divan
38. https://bheisler.github.io/criterion.rs/book/user_guide/command_line_options.html
39. https://pytest-benchmark.readthedocs.io/en/latest/usage.html
40. https://vitest.dev/guide/features.html#benchmarking

# Research: runnable tests in Python (issue 1272, map 1268)

Date of research: 2026-12-22. Public repo: generic content only.

Labels: FACT (numbered source from the Sources list, or "trial" = run here), INFERENCE (reasoned from facts), UNTESTED (not run, or not confirmed in a page).

Trial setup: Python 3.12.3 in a fresh venv, no global install. pytest 9.2.0, pytest-xdist 3.9.0, pytest-timeout 2.4.0, pytest-randomly 5.1.0, pytest-asyncio 1.5.0, pytest-rerunfailures 16.7, hypothesis 6.177.3, syrupy 7.0.4, time-machine 3.6.0, freezegun 1.5.5. Workers never above 2. Commands are the plain ones named below; `-p no:randomly` was added where order mattered because randomly was installed.

## Key findings

1. pytest exit codes: 0 pass, 1 test failed, 2 interrupted, 3 internal error, 4 usage error, 5 no tests collected, 6 too many warnings. FACT [1]. A collection error (a failing import, an unregistered marker under `--strict-markers`) also gives exit 2, not 1. FACT trial.
2. "No test collected" is exit 5 for pytest and for `python -m unittest` (3.12 trial). It is hit by `-k` or `-m` that match nothing, and by an empty folder. A missing path or a bad flag is exit 4. FACT [1][11] trial. A run that must not select nothing has to treat 5 as a failure; pytest has no core flag to turn 5 into 0 (the flag `--suppress-no-test-exit-code` is a plugin option and is a usage error, exit 4, in a plain install). FACT trial.
3. Default file patterns: pytest `test_*.py` and `*_test.py`; unittest discover `test*.py`. A file outside the pattern is still run when named on the command line. FACT [2][3] trial.
4. Config precedence for pytest: first match wins, files are never merged: `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`, `pyproject.toml` (only with a `[tool.pytest]` or `[tool.pytest.ini_options]` table), `tox.ini` (needs `[pytest]`), `setup.cfg` (needs `[tool:pytest]`). `-c` forces a file and `-o name=value` overrides one option. FACT [4] trial.
5. Parallel and order: pytest-xdist `-n <N>` (`-n 0` turns it off, `-n auto` is one per physical core, `--maxprocesses` caps it). pytest-randomly shuffles order by default once installed and prints the seed. pytest-timeout does nothing until a timeout is set. pytest-rerunfailures hides a flaky test: a test that passes on rerun gives exit 0. FACT [5][6][7][8][9] trial.

## Facts by topic

### 1. Single-run command and exit codes

- `pytest` and `python -m pytest` both run once and exit; there is no watch mode in core pytest. `python -m pytest` also adds the current folder to `sys.path`. FACT [2][10]
- Exit codes (docs wording): 0 all collected and passed; 1 collected and run but some failed; 2 interrupted by the user; 3 internal error or a plugin raised on import; 4 usage error, including a plugin that cannot be found or a `conftest.py` that fails to import; 5 no tests collected; 6 maximum number of warnings exceeded (`--max-warnings`). FACT [1]
- Trial results, exit codes: a failing test = 1; an import error in a test file = 2 ("Interrupted: 1 error during collection"); an empty folder = 5; `-k nomatch` = 5; `-m nomark` (marker that selects nothing) = 5; a path that does not exist = 4; an unknown flag = 4; a node id with an unknown test name = 4; an unregistered marker with `--strict-markers` = 2; the same without the flag = 0 plus a warning. FACT trial
- The docs describe exit 2 only as "interrupted by the user". The trial shows collection errors use it too. FACT [1] trial
- `--collect-only` / `--co` lists node ids and runs nothing. With `-q` it prints one id per line, useful for a "what would this group select" check. `--collect-only` on a file outside the pattern collects nothing from it unless the file is named. FACT trial [10]
- `--lf` reruns last failures; `-x` stops at the first failure; `--maxfail=N` stops after N. FACT trial (help text)
- Trial: after a run with one failed test, `--collect-only --verbosity=-1` listed fewer tests with `--lf`, `--sw`, `--stepwise`, `--sw-skip` or `--stepwise-skip`, on the command line or in `addopts`; `-o addopts=""` gave the full list again. It listed every test with `--ff`, `--nf`, `-x`, `--maxfail=1`, `--sw-reset` and `--stepwise-reset`. FACT trial
- unittest: `python -m unittest` is discovery. Exit 0 ok, 1 failure or error, 5 "no tests were run or skipped". Trial on 3.12: `discover -s <empty folder>` printed "NO TESTS RAN", exit 5; `-k zzz` exit 5; a module name that does not import exits 1 with an error count (not 4). FACT [11] trial
- Trial on 3.12: `discover -k test_price.` with a broken `test_other.py` still ran the failed import of `test_other.py` as an error and exited 1. FACT trial
- INFERENCE: for a single-run command in the rules file, `pytest` (or the project wrapper) is enough; `python -m unittest` needs no flag for a single run.

### 2. Selection

- By file or folder: `pytest tests/test_a.py`, `pytest tests/`. Several arguments give the union. FACT [10]
- By node id: `pytest tests/test_a.py::test_f`, `tests/test_a.py::TestK::test_one`, parametrized `test_f[param]`. A node id that names no test is exit 4. FACT [10] trial
- By name: `-k "expr"`, case-insensitive match on keywords (names of the file, class and function, markers), with `and`, `or`, `not`. FACT [10]
- By marker: `-m slow`, `-m "not slow"`. Markers should be registered in the `markers` ini key; `--strict-markers` (or the ini `strict_markers`) makes an unregistered marker an error (exit 2). `--strict` turns on `strict_config`, `strict_markers`, `strict_xfail` and more. FACT [4] trial
- By installed package: `pytest --pyargs pkg.testing`. FACT [10]
- Default folders: `testpaths` (ini) gives the folders searched when no path is on the command line; `norecursedirs` lists folders skipped in recursion. Their default values were not shown in the pages read; the existence of both is a fact from `pytest --help`. FACT trial; defaults UNTESTED
- Running from a sub folder: `pytest` run inside `tests/` still found the config of the parent (rootdir by common ancestor of the arguments) and used its `pythonpath`. FACT [4] trial
- unittest selection: `python -m unittest tests.test_mod`, `tests.test_mod.TestCase`, `tests.test_mod.TestCase.test_x`, and a file path `tests/test_mod.py` (converted to a module name). `-k` takes a pattern: substring match, case-sensitive, or `fnmatch` when it holds `*`. Discovery: `discover -s <start> -p <pattern> -t <top>`, default pattern `test*.py`, default start `.`. FACT [11]
- There is no marker in unittest. INFERENCE (none documented).

### 3. Configuration files and precedence

- pytest search order (first match wins, no merge): `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`. `pytest.toml` and `pytest.ini` match even if empty. `pyproject.toml` matches with a `[tool.pytest]` table (native TOML, since 9.0) or a `[tool.pytest.ini_options]` table (INI-style strings, since 6.0), and in the fallback also without a table (since 9.0; since 8.1 for the `ini_options` table). FACT [4]
- Trial, all four: with `pyproject.toml` (`ini_options` table) and `tox.ini` (`[pytest]`) present, the header said `configfile: pyproject.toml (WARNING: ignoring pytest config in tox.ini!)`. Adding `pytest.ini` made `pytest.ini` win and the header warned about the other two. `-c tox.ini` forced `tox.ini`. `-o addopts=""` cleared `addopts` from the winning file. A `pyproject.toml` with no pytest table was still reported as the `configfile` in 9.2. A `pytest.toml` won over a `[tool.pytest]` table. FACT trial
- Consequence: a stray `pytest.ini` silently disables the `pyproject.toml` settings (`addopts`, `markers`, `pythonpath`, `testpaths`). INFERENCE from the trial. A detector has to read the first matching file, not all files.
- `rootdir`: with `-c`, the directory of that file; else the common ancestor of the path arguments, searched upward for a config file; `--rootdir` forces it. It is used for node ids and the cache, and it does not change `sys.path`. FACT [4]
- `addopts` holds options that are always added to the command line. `-o addopts=""` clears it. FACT [4] trial. Because `addopts` can hold `-n`, `--timeout`, `-p no:randomly`, a detector must read it. INFERENCE
- unittest has no config file. INFERENCE: the docs read name none [11].

### 4. Parallel runs, worker limits, order, timeouts, durations

- pytest-xdist: `-n 3`; `-n 0` disables xdist and runs in the main process; `-n auto` = physical cores; `-n logical` = logical cores (needs Python 3.13 or psutil); `--maxprocesses=N` caps the count whatever `-n` says; env `PYTEST_XDIST_AUTO_NUM_WORKERS` sets what `auto` means. `-n 2` can be set in `addopts`. FACT [5][9]
- Trial: 4 tests that sleep 0.5 s: serial 2.02 s, `-n 2` 1.59 s, `-n auto --maxprocesses=2` 1.50 s (worker start cost shows). Inside a worker, `PYTEST_XDIST_WORKER` was `gw0` and `PYTEST_XDIST_WORKER_COUNT` was `2`. With `-n 0`, the worker variable was unset. FACT trial; [9] says the same for the variables
- Trial (pytest 9.2.0, pytest-xdist 3.9.0): `-n 2 -vv` printed for each test a line with the node id and a line `[gw0] [ 50%] PASSED <path>::<name>`; without `-n` the line was `<path>::<name> PASSED`. The `--durations` lines had the same form in both runs. FACT trial
- Trial (pytest 9.2.0): with `-q` or `-v` in `addopts`, `--collect-only -q` printed no node id; `--collect-only --verbosity=-1` printed one node id per line for each of them. FACT trial
- Distribution modes: `load` (default), `loadscope` (by class or module), `loadfile` (one file in one worker), `loadgroup` (the `xdist_group` mark), `worksteal`, `no`. FACT [5]
- A session-scoped fixture runs once per worker, not once per session. Shared setup needs a file lock. FACT [9]
- `print` output of a test under `-n 2 -s` did not show in the run (trial). UNTESTED as a general rule; read as: do not rely on printed worker output. INFERENCE
- Limit rule fit: the repo rule is at most 2 workers on the command line. For pytest that is `-n 2` (or `-n auto --maxprocesses=2`). If the committed config already sets `-n` in `addopts`, pass nothing. FACT trial for the forms; the rule itself is from the owner
- pytest-randomly: after install it shuffles order (modules, then classes, then functions) and reseeds `random` (and Faker, NumPy legacy state, factory_boy) before each test. The seed is printed as `Using --randomly-seed=N`. `--randomly-seed=N` repeats an order (trial: seed 1 gave the same order twice); `--randomly-seed=last` reuses the previous seed; `-p no:randomly` turns it off; `--randomly-dont-reorganize` keeps the order but reseeds; `--randomly-dont-reset-seed` keeps the order shuffle but not the reseed. It supports xdist. FACT [6] trial
- Trial: installing the plugin changed the order of 4 tests with no flag. FACT trial. INFERENCE: a repo that has the plugin has random order on without a flag; a detector can read it from the dependency list.
- pytest-timeout: no timeout by default. `--timeout=N`, ini `timeout = N` (lowest priority), env `PYTEST_TIMEOUT`, marker `@pytest.mark.timeout(N)` (highest). Method `signal` (default where SIGALRM exists; the test fails, the run goes on) or `thread` (the whole process is ended, with no teardown). `0` disables. FACT [7] Trial: `--timeout=1` on a 5 s sleep: the test failed with "Timeout (>1.0s) from pytest-timeout.", exit 1, the run ended at 1.02 s. FACT trial
- Durations: `--durations=N` lists the N slowest setup, call and teardown phases (0 = all); `--durations-min=S` sets the lowest duration shown. Trial: `--durations=2` printed two lines `0.50s call test_par.py::test_sleep[0]`. FACT trial (help text)
- unittest: `--durations N` (3.12+), `-f` failfast, `-b` buffer output, `--locals`. FACT [11]. unittest has no parallel mode in the docs read. UNTESTED for a negative.

### 5. Layout, file patterns, import modes, path derivation

- File patterns (pytest): `test_*.py` or `*_test.py`. Test functions: `test`-prefixed, at module level or in a class `Test*` with no `__init__`. `unittest.TestCase` subclasses are collected. FACT [2] Trial: `calc_test.py`, `test_unit.py` (a `TestCase`), `test_calc.py` were collected; `check_x.py` was not (until named on the command line; then 1 passed). FACT trial
- The ini keys `python_files`, `python_classes`, `python_functions` change those patterns. Their default text was not in a page read, only the keys in `--help`; the default patterns are from [2]. FACT (keys, trial); defaults FACT [2]
- Layouts named in the docs: tests outside the code (`tests/` beside `src/`); tests inside the package (run with `pytest --pyargs mypkg`); `src` layout (strongly suggested with `prepend`). FACT [2]
- Import modes: default `prepend`; also `append` and `importlib`. `importlib` is the recommended one for new projects and does not change `sys.path`. With `prepend` test file base names must be unique, or each folder needs an `__init__.py`. FACT [2]
- Trial: two `test_x.py` in `a/` and `b/` with no `__init__.py`: default `prepend` gave "import file mismatch", exit 2 (also when the two files were named on the command line); `--import-mode=importlib` ran both, exit 0. FACT trial
- Importing the code under test: with a `src` layout and no install, `pythonpath = ["src"]` in the config (or an editable install, or `PYTHONPATH=src`) is needed; trial with `pythonpath = ["src"]` imported `pkg.calc` from a test in `tests/`. FACT [2] trial
- INFERENCE for path derivation of a product file `P` (module `pkg/calc.py`): mirrored layout = `tests/test_calc.py` or `tests/<pkg>/test_calc.py`; co-located = `pkg/test_calc.py` (rare; needs `__init__.py` or `importlib`). With `prepend` a mirrored tree needs a unique base name or `__init__.py` in every test folder; with `importlib` a plain mirror works. Read the existing layout first, then the config `python_files`, `testpaths`, `--import-mode`.
- `conftest.py` is collected by folder and is never a test file; a bad `conftest.py` is exit 4. FACT [1] (exit-code text); [2] does not state the first part: UNTESTED
- unittest imports by module name; a test folder needs to be importable for `discover` (`-t` sets the top). FACT [11] (options); the need for `__init__.py` was not shown in the page read. UNTESTED

### 6. Libraries

- Hypothesis (property tests): `@given(strategies)`. Defaults: `max_examples=100`; `deadline` 200 ms (off on CI); `derandomize` false (true on CI); failures stored in `.hypothesis/examples`. Profiles `default` and `ci` are built in; `ci` is chosen when the env var `CI` is set; `register_profile` and `load_profile` change them. pytest option `--hypothesis-seed`. FACT [12] Trial: `@given(st.integers(min_value=0))` with `assert a < 10` failed with the shrunk case `a=10`; a `.hypothesis` folder was created in the working folder (so ignore it in git). FACT trial
- Snapshots (syrupy): the `snapshot` fixture; `assert value == snapshot`; stored in `__snapshots__/<file>.ambr` beside the test. A missing snapshot fails the test; `--snapshot-update` writes and removes unused; `--snapshot-update-new-only` writes only the missing; unused snapshots fail the run unless `--snapshot-warn-unused`. FACT [13] Trial: missing snapshot failed ("Snapshot 'test_snap' does not exist!"); `--snapshot-update` generated `test_libs.ambr`. FACT trial
- Async tests (pytest-asyncio): default mode `strict`: a test needs `@pytest.mark.asyncio`. `--asyncio-mode=auto` or the ini `asyncio_mode = auto` marks all. `asyncio_default_fixture_loop_scope` unset follows the fixture scope and will change to `function`; `asyncio_default_test_loop_scope` unset is function scope. FACT [14] Trial (pytest 9.2, plugin 1.5.0): an `async def` test with no marker in strict mode failed with "async def functions are not natively supported" (a failure, not a skip); with the marker it passed; a deprecation warning prints while the fixture loop scope is unset. FACT trial
- Fake clocks: time-machine `@time_machine.travel("2020-01-01 00:00 UTC", tick=False)` (decorator, also a context manager); trial: `datetime.now(utc).year == 2020` passed. FACT [15] trial. freezegun `@freeze_time(...)`: patches `datetime` and `time.time()`, `time.monotonic()`; does not change default arguments evaluated at import; has an ignore list; `real_asyncio` option for event loops. FACT [16] time-machine details (tick, async, thread limits) were not in the page read. UNTESTED
- Fakes in general: `unittest.mock` (stdlib) and pytest's `monkeypatch` and `tmp_path` fixtures. The pages for these were not read in this research. UNTESTED
- Reruns (pytest-rerunfailures): `--reruns N`, `--reruns-delay S`, `@pytest.mark.flaky(reruns=N)`, `--only-rerun REGEX`. A test that fails then passes counts as passed. Trial: the summary was `1 passed, 1 rerun`, exit 0. `--fail-on-flaky` (since 15.0) makes the run exit 7 when a test passed on rerun; trial exit 7. FACT [17] trial. Rule fit: `--reruns` in `addopts` or in the command hides a flaky test; `--fail-on-flaky` exposes it. INFERENCE
- Other plugins listed by the sources read: none beyond the above. Mutation tools are out of this research.

### 7. Detecting the package manager and the runner

- uv: `pyproject.toml` plus `uv.lock` (cross-platform lock file, not edited by hand); run a command in the project environment with `uv run <cmd>`, which creates or updates the environment first. FACT [18]
- Poetry: `poetry.lock` committed; `poetry run <cmd>` runs inside the project environment; before Poetry 2.0 dependencies lived in `tool.poetry.dependencies`, now `project.dependencies` is preferred. FACT [19]
- nox: `noxfile.py`; sessions are functions with `@nox.session`; `nox -s <name>` selects one; arguments after `--` reach `session.posargs`; a session calls `session.run("pytest", ...)` with each argument its own string. FACT [20]
- tox: its config page failed to load in this research; the file names (`tox.ini`, `[tool.tox]`, `tox.toml`) and the `commands` key are UNTESTED here.
- pdm, hatch, pipenv, conda, plain `requirements*.txt`: not read. UNTESTED. INFERENCE: a lock file name (`pdm.lock`, `Pipfile.lock`) or a `requirements*.txt` identifies the manager; the single-run command then needs the manager's run prefix or an activated venv.
- Runner detection (INFERENCE from the facts above): pytest if `pytest` is in the dependencies, a pytest config table or file (see section 3) exists, or the files use `pytest` imports or bare `assert`; unittest if tests subclass `unittest.TestCase` and no pytest signal exists. pytest also runs `TestCase` classes [2], so a mixed repo is a pytest repo.
- Plugins that change a default (read from the dependency list and `addopts`): `pytest-xdist` (`-n`), `pytest-randomly` (order), `pytest-timeout`, `pytest-rerunfailures`, `pytest-asyncio` (mode), `syrupy`, `hypothesis`. INFERENCE

## Default test file patterns, side by side

| Runner | Default patterns | Source |
|---|---|---|
| Rust: cargo test (nextest runs the same test binaries) | No file name pattern. A `#[test]` function in `src` of a lib or bin target is a unit test. In `tests/`: `tests/*.rs` and `tests/*/main.rs`; each is its own crate. `autotests = false` turns discovery off. | [21][22]. nextest = same binaries: INFERENCE (not re-read here) |
| TypeScript: Vitest | `**/*.{test,spec}.?(c\|m)[jt]s?(x)` | [23] |
| TypeScript: Jest | `testMatch`: `**/__tests__/**/*.?([mc])[jt]s?(x)` and `**/?(*.)+(spec\|test).?([mc])[jt]s?(x)`; or `testRegex` `(/__tests__/.*\|(\.\|/)(test\|spec))\.[mc]?[jt]sx?$` (not both) | [24] |
| TypeScript: node:test | `**/*.test.*`, `**/*-test.*`, `**/*_test.*`, `**/test-*.*`, `**/test.*`, `**/test/**/*.*` for `cjs,mjs,js`; the `cts,mts,ts` forms too unless `--no-strip-types` | [25] |
| Python: pytest | `test_*.py` and `*_test.py` (ini `python_files` changes it) | [2] trial |
| Python: unittest discover | `test*.py` (option `-p`) | [11] |

Observations (INFERENCE from the table): the three ecosystems differ in kind. Rust has a folder rule and an in-file rule, not a name rule. TypeScript uses an infix (`name.test.ts`) in all three runners; Node adds `-test`, `_test`, `test-` and a `test/` folder. Python uses a prefix (`test_name.py`) and a suffix (`name_test.py`) for pytest, and a prefix only for unittest. A naming setting per language therefore holds a pattern or a folder (Rust: `tests/`), and the default for Python is a prefix. `_test` is accepted by Node and pytest only; `.test.` by the three TypeScript runners only.

## Recommended scope of `entries/python.md`

1. Runners: pytest in full (it also runs `unittest.TestCase`); unittest as a short section (command, discovery pattern, selection, exit codes, `-k`). Reason: key findings 1 to 3 and section 7. INFERENCE
2. Detection notes: config file order and the first-match rule; read `addopts`, `testpaths`, `python_files`, `markers`, `pythonpath`, `--import-mode`; package manager from lock files (uv, Poetry, nox confirmed; tox, pdm, hatch, pipenv listed as UNTESTED); plugin list from the dependency files.
3. Commands: single run; run by path, node id, `-k`, `-m`; list with `--collect-only -q`; worker form `-n 2`; random order off or seed; timeout; durations; exit codes with "5 is no test collected, treat as a failure unless the group may be empty".
4. Group selector table: folder or file, node id, `-k`, `-m` (readable); `-n`, `--lf`, `--co`, `-p no:...` as non-selecting tokens; unknown plugin options unreadable.
5. Layout and write location: mirrored `tests/test_<stem>.py` as default; co-located only when the repo does it; note `prepend` name clash and `importlib`.
6. Libraries: Hypothesis (profiles, `.hypothesis` folder), syrupy (missing snapshot fails, update flag), pytest-asyncio (strict mode marker), time-machine and freezegun, `monkeypatch`/`tmp_path`/`unittest.mock` as one how-to line each (UNTESTED here), reruns as a flaky-hiding smell with `--fail-on-flaky`.
7. Rules to cover: no fixed-order dependence (randomly), no sleep, no network in small tests, timeout set, reruns not in the default command, markers registered with `--strict-markers`. INFERENCE from the facts; severities belong to the general file.

## Gaps

- tox config page did not load; pdm, hatch, pipenv, conda not read.
- Default values of `testpaths` and `norecursedirs` were not read (keys confirmed in `--help`).
- time-machine details (tick, async, threads), `unittest.mock`, `monkeypatch`, `tmp_path`, `pytest-mock`, `pytest-django`, `pytest-cov`, `responses`/`respx`/`httpx` mocking: not read.
- Whether unittest ever reads a config file or runs in parallel: only the absence in the pages read.
- `--lf`, `-x`, `--maxfail`: only the help text and a trial of `--lf`.
- `-n` with `-s` output behavior not explained; xdist with `--pdb` and `-p randomly` ordering across workers not tested.
- pytest-timeout and pytest-randomly were read from the project pages (GitHub), not from a docs site; the PyPI and docs-site fetches failed.
- Exit code 5 for unittest: the docs say "no tests were run or skipped" without a version note in the part read; trial only on 3.12.3. Older Pythons are UNTESTED.
- nextest default patterns were not re-read; the Rust row is from the Cargo pages.
- Mutation tools (map decision) are not covered here.

## Sources

[1] https://docs.pytest.org/en/stable/reference/exit-codes.html
[2] https://docs.pytest.org/en/stable/explanation/goodpractices.html
[3] https://docs.python.org/3/library/unittest.html (discovery options, default `test*.py`)
[4] https://docs.pytest.org/en/stable/reference/customize.html
[5] https://pytest-xdist.readthedocs.io/en/stable/distribution.html
[6] https://github.com/pytest-dev/pytest-randomly
[7] https://github.com/pytest-dev/pytest-timeout
[8] https://pypi.org/project/pytest-rerunfailures/ (same text as [17])
[9] https://pytest-xdist.readthedocs.io/en/stable/how-to.html
[10] https://docs.pytest.org/en/stable/how-to/usage.html
[11] https://docs.python.org/3/library/unittest.html
[12] https://hypothesis.readthedocs.io/en/latest/reference/api.html
[13] https://github.com/syrupy-project/syrupy
[14] https://pytest-asyncio.readthedocs.io/en/stable/reference/configuration.html
[15] https://github.com/adamchainz/time-machine
[16] https://github.com/spulec/freezegun
[17] https://pypi.org/project/pytest-rerunfailures/
[18] https://docs.astral.sh/uv/concepts/projects/layout/
[19] https://python-poetry.org/docs/basic-usage/
[20] https://nox.thea.codes/en/stable/config.html
[21] https://doc.rust-lang.org/cargo/reference/cargo-targets.html
[22] https://doc.rust-lang.org/cargo/guide/project-layout.html
[23] https://vitest.dev/config/include
[24] https://jestjs.io/docs/configuration
[25] https://nodejs.org/api/test.html

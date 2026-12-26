# Python entry

This file is loaded for a file whose `detected.entries` value is `python`, after [general.md](../general.md). It holds how-to and check details only. The rule text, the severities and the report contract live in the general file, in [review.md](../review.md) and in [write.md](../write.md). The facts below come from [docs/research/testing-python.md](../../../docs/research/testing-python.md) and from the pages that the facts link; they are research facts, not settings of the repo rules file.

The runner of the language is `rules.settings.runner.python.name`, else `detected.facts.python.runner.name`. It is `pytest` or `unittest`. pytest also runs `unittest.TestCase` tests, so a repo with both is a pytest repo ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/unittest.html)). For any other value (null included), no runner content applies: no command form, no group selector reading, no list command and no runner check detail. The general file alone decides every rule for that runner. The sections below are for pytest, except where a line or a sub-section names `unittest`.

## Detection notes

Read these intake facts of the language `python` first: `detected.facts.python.runner.name`, `.commands.test`, `.commands.worker_flag`, `.layout.test_paths`, `.runner.addopts`, `.runner.testpaths`, `.runner.python_files`, `.runner.markers`, `.runner.pythonpath` and `.groups`. The rules file value wins over the detected fact (`rules.settings.commands.python`, `rules.settings.runner.python` and `rules.settings.groups`).

- The single-run command is `pytest`, or `python -m unittest`. With a `uv.lock` it has the prefix `uv run`, and with a `poetry.lock` the prefix `poetry run`. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/usage.html), [docs.python.org page](https://docs.python.org/3/library/unittest.html), [docs.astral.sh page](https://docs.astral.sh/uv/concepts/projects/layout/), [python-poetry.org page](https://python-poetry.org/docs/basic-usage/).
- The pytest settings come from the first config file that applies. The source of each config fact names that file. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/customize.html).
- The worker flag is `-n`, and only with the dependency pytest-xdist. Else it is null. Sources: [pytest-xdist.readthedocs.io page](https://pytest-xdist.readthedocs.io/en/stable/distribution.html).
- Read `runner.addopts` before a run: it holds options that pytest adds to every command line. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/customize.html).
- Read the test files beside the product files and under `tests/` for the import style of a new test file.

## Commands

The product command that runs tests is `commands.python.test` (recorded, else detected), or the `command` of a group of the language.

- Worker flag for 2 workers: `-n 2`. When the command or `addopts` holds `-n` or `--numprocesses`, set `-n 2` on the command line, also when the worker-flag fact is null. Else, with no worker flag, run without one. Sources: [pytest-xdist.readthedocs.io page](https://pytest-xdist.readthedocs.io/en/stable/distribution.html).
- Narrowing a run: append the test file paths as operands. A file is run when it is named, also when it does not fit the `python_files` patterns ([research trial](../../../docs/research/testing-python.md)).
- Reporter argument: `-vv --durations=0`. Without workers it prints one line per test case, `<path>::<name> PASSED`. With `-n` the result line is `[gw0] [ 50%] PASSED <path>::<name>`, after a line with the node id. Both runs print one duration line per phase, `0.50s call     <path>::<name>`. The duration of a test case is its `call` line ([research trial](../../../docs/research/testing-python.md)).
- Update mode: `--snapshot-update` (syrupy), in the command or in `addopts`. Sources: [github.com page](https://github.com/syrupy-project/syrupy).
- Watch command: pytest has none. This entry names no watch form. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/usage.html).
- Exit code 5 is an empty run: no test was collected or selected. Its result is `not run (no test collected)`, never `pass` and never `fail`. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/exit-codes.html).
- List command, for the membership of a group: take the group command, remove the worker flag, the reporter options, each `-q`, `-v` and `-vv`, and `--lf` (`--last-failed`), `--sw` (`--stepwise`) and `--sw-skip` (`--stepwise-skip`), which leave tests of the last run out, and add `--collect-only --verbosity=-1` at the end. That flag sets the level whatever `addopts` holds. When `addopts` holds one of the removed last-run options, also add `-o addopts="<the other options of addopts>"`. `--ff`, `--nf`, `-x` and `--maxfail` stay: they change the order or the stop, not the collected set. `--ignore`, `--ignore-glob` and `--deselect` stay: they are part of the selection of the group ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/cache.html), [research trial](../../../docs/research/testing-python.md)). Each output line that names a test is a node id, `<path>::<name>`. A file is selected when a line starts with its path and `::`. Exit code 5 of this command means that the group selects nothing. Any other non-zero exit code means that the list command failed. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html).

### Group selector table

Read a group command as tokens. Skip leading `NAME=value` assignments, the prefix `uv run` or `poetry run`, and `python -m` before `pytest`. A program name can have a folder, as in `.venv/bin/python`, and `python3` reads as `python`. A flag with a value reads the same in the forms `--flag value` and `--flag=value`. Each token after `pytest` belongs to one class. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/usage.html), [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html), [pytest-xdist.readthedocs.io page](https://pytest-xdist.readthedocs.io/en/stable/distribution.html).

| Class | Tokens | Review reads it as | Write: can the group select a file |
|---|---|---|---|
| Path operand | a file or a folder | the test files that equal it or are below it; several operands select the union | yes, when the derived path equals it or is below it |
| Node id | `<path>::<name>` | that one test, class or parametrized case | no file |
| Name | `-k <name>`, with one plain name (no `and`, `or`, `not` or bracket) | the test cases whose names or markers hold the name, without regard to case | no file |
| Marker | `-m <marker>`, with one plain marker | the test cases that carry `pytest.mark.<marker>`, also through `pytestmark` | no file |
| Fixed | `-n <n>` (`--numprocesses <n>`), `--lf` (`--last-failed`), `--co` (`--collect-only`), `-v` (`--verbose`), `-vv`, `-q` (`--quiet`), `-x` (`--exitfirst`), `--maxfail <n>`, `--tb <style>`, `-p <plugin>`, `--durations <n>`, `--strict-markers` | no selector | narrows nothing |
| Unreadable | a boolean expression of `-k` or `-m`, `--ignore`, `--ignore-glob`, `--deselect`, and every other token | unreadable | no file |

- Selection state for review. The first item that applies gives the state. (1) A token of the unreadable class: the group is unreadable for the general file, and the list command decides its membership. When that command fails, the group stays unreadable and the `Not checked:` line names it. (2) Otherwise path operands and node ids select the union, and a name or a marker narrows that selection (the intersection). (3) A group with Fixed tokens only, or no token, has no selector: it selects every test case that the runner collects in the language root.
- Selection state for write. A group with a token of the node id, name, marker or unreadable class selects no file. Otherwise it selects the derived path when a path operand selects it, or when it has no path operand and pytest collects that path in the language root, by its default file patterns and its config (for example `testpaths`; [pytest](https://docs.pytest.org/en/stable/reference/reference.html#confval-testpaths)). Write runs no list command, because its file may not exist yet.

### unittest

The single-run form is `python -m unittest`. It has no config file, no marker and no parallel mode in the pages read, so there is no worker flag ([research trial](../../../docs/research/testing-python.md)).

- File pattern: `test*.py`. Discovery starts in the current folder, or in the `-s` folder. It enters a subfolder only when the subfolder holds `__init__.py`. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- Selection: a dotted module (`tests.test_price`), class or method name, or a file path, selects those tests. `discover -s <start> -p <pattern> -t <top>` selects the files below the start folder. `-k <pattern>` filters by name. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- Narrowing a run: a command with no `discover` takes the test file paths as operands. `discover` reads operands as the start folder, the pattern and the top folder, so append no path to it. Add `-k <stem>.` for each test file instead, where `<stem>` is the file name without `.py` ([docs.python.org page](https://docs.python.org/3/library/unittest.html)). A file with the same name in another folder also runs, and so does a file that fails to import ([research trial](../../../docs/research/testing-python.md)).
- Write can read three forms of a group: the bare command (the default discovery, so only `test*.py` files in packages below the start folder), file path or module operands, and `discover` with `-s`, with a start folder as its one operand, or with neither (and no pattern). A group with `-k`, a class or method name, or any other flag than `-v`, `-f` and `-b` selects no file for write. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- Exit codes: 0 is a pass, 1 is a failure or an error, and 5 means that no test ran and none was skipped (Python 3.12). A run with each test skipped exits 0. Exit code 5 is `not run (no test collected)`. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- A test folder with no `__init__.py`, below the start folder, is not discovered. Write then names that folder in the Reason cell of each test case that it puts there: `python -m unittest` does not run the file until the folder holds `__init__.py`. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- Reporter argument: `-v`. It names each test case. This entry reads no per-test duration of `unittest`, so `RUN-04` gets the `Not checked:` entry of a run with no duration. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).
- List command: none. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.html).

## Runner facts

Each fact below is confirmed from the linked page, or is marked as unconfirmed and not used.

- Confirmed: exit codes of pytest: 0 pass, 1 test failed, 2 interrupted (a collection error gives it too, as the [research trial](../../../docs/research/testing-python.md) shows), 3 internal error, 4 usage error, 5 no tests collected, 6 too many warnings ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/exit-codes.html))
- Confirmed: default test files are `test_*.py` and `*_test.py`, and `python_files` changes them; with the default import mode `prepend`, two test files with one base name need an `__init__.py` in their folders ([docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/goodpractices.html))
- Confirmed: config files: the first of `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini` and `setup.cfg` that applies is used and the others are ignored; `addopts` adds options to each run, and `pythonpath` adds folders to the import path ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/customize.html))
- Confirmed: selection by file, folder, node id, `-k` and `-m`, `python -m pytest`, `--durations`, and durations below 0.005 s shown only with `-vv` ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/usage.html))
- Confirmed: core pytest has no watch mode: one command runs the tests once and exits ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/usage.html))
- Confirmed: `-x`, `--maxfail`, `--tb`, `-p` and `--strict-markers` select no test, and the module variable `pytestmark` marks each test of its module ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html))
- Confirmed: `--lf` runs only the tests that failed last ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/cache.html))
- Confirmed: `--ignore`, `--ignore-glob` and `--deselect` leave tests out ([docs.pytest.org page](https://docs.pytest.org/en/stable/example/pythoncollection.html))
- Confirmed: `--verbosity=<n>` sets the verbosity level, and `--verbosity=-1` with `--collect-only` prints one node id per line ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html), [research trial](../../../docs/research/testing-python.md))
- Confirmed: `--collect-only` (`--co`) lists the tests and runs none ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html))
- Confirmed: `-n <n>` of pytest-xdist runs the tests in worker processes, and `-n 0` turns it off ([pytest-xdist page](https://pytest-xdist.readthedocs.io/en/stable/distribution.html)); a session fixture runs once in each worker ([pytest-xdist page](https://pytest-xdist.readthedocs.io/en/stable/how-to.html))
- Confirmed: `--reruns` of pytest-rerunfailures counts a test that passes on a rerun as passed, and `--fail-on-flaky` fails such a run; `@pytest.mark.flaky(reruns=<n>)` reruns one test ([pypi.org page](https://pypi.org/project/pytest-rerunfailures/))
- Confirmed: pytest-randomly shuffles the test order once it is installed ([github.com page](https://github.com/pytest-dev/pytest-randomly))
- Confirmed: `unittest` discovery with the pattern `test*.py`, its `-s`, `-p`, `-t`, `-k`, `-v`, `-f` and `-b` options, selection by dotted module, class, method or file path, discovery only of subfolders that hold `__init__.py`, exit code 0 for a pass and 1 for a failure or an error, and exit code 5 when no test ran and none was skipped ([docs.python.org page](https://docs.python.org/3/library/unittest.html))
- Confirmed: `uv run <command>` runs in the environment of a project with a `uv.lock` ([docs.astral.sh page](https://docs.astral.sh/uv/concepts/projects/layout/))
- Confirmed: `poetry run <command>` runs in the environment of a project with a `poetry.lock` ([python-poetry.org page](https://python-poetry.org/docs/basic-usage/))
- Unconfirmed, not used: a `unittest` rerun or parallel mode, a `unittest` list command, and the default values of `testpaths` and `norecursedirs` ([research gaps](../../../docs/research/testing-python.md)).

## Layout

- An existing test file comes first, as item (b) of "Test location" in [write.md](../write.md) says. A recorded path pattern comes before rows 3 and 4 of the table below. A file with the role `support` has no test location with a pattern too.
- Path derivation (the path that a loaded entry derives for a product file `P`). All paths are relative to the language root `R`. The path that write reports is the derived path prefixed with `R` (no prefix when `R` is the repo root). `<stem>` is the file name without `.py`, `<dir>` is the folder of `P`, and `<subdir>` is `<dir>` without its first folder. The first row that applies decides.

| # | State of `P` | Derived path |
|---|---|---|
| 1 | `P` has the role `support` (`conftest.py`, `setup.py`, `noxfile.py`, `*.config.py`), is outside `R`, or has an extension other than `.py` | none (`no test location is known`) |
| 2 | A test file of `P` exists that the runner collects (see below): `tests/test_<stem>.py`, `tests/<subdir>/test_<stem>.py`, `tests/<stem>_test.py`, `<dir>/test_<stem>.py` or `<dir>/<stem>_test.py` | the first of these that exists; write adds test cases to it |
| 3 | The layout is co-located: `test_paths` holds neither `tests` nor `test`, and holds `.` or the first folder of `P` | `<dir>/test_<stem>.py` |
| 4 | Every other state | `tests/test_<stem>.py` |

- The runner must collect the derived path. The **search folders** are the path operands of `commands.python.test` (rules value, else detected), or for `unittest` the start folder of `discover` (the `-s` value, else the first operand). With no such folder, pytest takes its setting `testpaths` (rules value, else detected) ([docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/goodpractices.html)). The **file pattern** is, for pytest, `python_files` (rules value, else detected), else `test_*.py` and `*_test.py` ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/reference.html), [research trial](../../../docs/research/testing-python.md)). For `unittest` it is the pattern of `discover` (the `-p` value, else the second operand), else `test*.py` ([docs.python.org page](https://docs.python.org/3/library/unittest.html)).
- Apply the search folders and the file pattern to rows 2 to 4. Row 2 takes only a file that fits the pattern and, when search folders are set, is one of them or is below one. When `test_<stem>.py` fits no pattern, the file name of rows 3 and 4 is the first pattern with its `*` replaced by `<stem>`; a pattern with no `*` gives none (`no test location is known`). When search folders are set, row 3 applies only when `<dir>` is below one of them, and row 4 uses `tests/` only when `tests` is one of them or is below one. Else row 4 uses their first folder that holds no wildcard. With no such folder, row 4 gives none. When the command names only files or modules, it collects no new file, so rows 3 and 4 give none.
- With pytest and its default import mode `prepend`, two test files with one base name need an `__init__.py` in their folders ([docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/pythonpath.html)). A new path of rows 3 and 4, or from a recorded pattern (item (d) or (f) of "Test location" in [write.md](../write.md)), that breaks this gives none (`no test location is known`), because pytest would fail at collection for the whole run. The new path of a `NAME-01` rename that breaks this is not used: do not rename, and report `not fixed (<new path> breaks test collection)`. This does not apply when `addopts` or the command sets `--import-mode=importlib`.
- Product files with the same stem can share one test file. When the file exists, write adds its test cases to it.
- This entry names no group path: state 4 of "Test location" in [write.md](../write.md) never applies to Python.
- A test file imports the product module by its package name. `runner.pythonpath` or the installed project makes the import work. Use the import style of the neighbor files. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/customize.html), [docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/goodpractices.html).
- `conftest.py` holds the fixtures of its folder, which the tests share ([docs.pytest.org page](https://docs.pytest.org/en/stable/reference/fixtures.html)). It does not fit the default test file patterns ([docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/goodpractices.html)), so write adds no test case to it.

## Libraries

- Property: Hypothesis. A test takes values from `@given` strategies; `@example` pins a value; `derandomize=True` or the `ci` profile repeats the values ([hypothesis.readthedocs.io page](https://hypothesis.readthedocs.io/en/latest/reference/api.html)). Hypothesis stores failing examples in `.hypothesis/` ([hypothesis.readthedocs.io page](https://hypothesis.readthedocs.io/en/latest/reference/api.html)).
- Snapshot: syrupy. `assert value == snapshot` compares with `__snapshots__/<test file name>.ambr` beside the test; a missing snapshot fails the test, and `--snapshot-update` writes it, and `--snapshot-update-new-only` writes only the missing ones ([github.com page](https://github.com/syrupy-project/syrupy))
- Async: pytest-asyncio. In its default `strict` mode an async test needs `@pytest.mark.asyncio` ([pytest-asyncio page](https://pytest-asyncio.readthedocs.io/en/stable/reference/configuration.html)). `unittest` has `IsolatedAsyncioTestCase` ([docs.python.org page](https://docs.python.org/3/library/unittest.html))
- Fake clock: time-machine, `time_machine.travel(<aware datetime>, tick=False)`; its traveller has `shift()` and `move_to()`. Its list of replaced functions holds `time.time` and not `time.sleep` or `time.monotonic` ([time-machine page](https://time-machine.readthedocs.io/en/latest/usage.html)). Or freezegun, `@freeze_time(...)`, which replaces the `datetime` calls, `time.time()` and `time.monotonic()` ([github.com page](https://github.com/spulec/freezegun))
- Patch: the pytest fixture `monkeypatch` has `setattr`, `delattr`, `setitem`, `delitem`, `setenv`, `delenv`, `syspath_prepend` and `chdir`, and undoes each change after the test ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/monkeypatch.html))
- Mocks: `unittest.mock.patch` undoes its change when the function or the `with` block ends. Patch the name where the code looks it up. `autospec=True` checks call signatures. `AsyncMock` returns an awaitable ([docs.python.org page](https://docs.python.org/3/library/unittest.mock.html))
- Temp folder: the pytest fixture `tmp_path` is a folder of its own for each test ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/tmp_path.html))

## Rules

### ASSERT-01

**How to write**: end each test with a plain `assert`, `pytest.raises`, `pytest.warns` or a snapshot comparison ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/assert.html)). In `unittest`, use a `self.assert*` method ([docs.python.org page](https://docs.python.org/3/library/unittest.html)).

**Check details**: a test function with no `assert`, `pytest.raises`, `pytest.warns`, `pytest.fail`, `self.assert*` or mock assertion method is a candidate. A test that only calls the code, or only prints, has no assertion. Read helper functions that assert. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/assert.html), [docs.python.org page](https://docs.python.org/3/library/unittest.html), [docs.python.org page](https://docs.python.org/3/library/unittest.mock.html).

### ASSERT-02

**How to write**: compute the expected value by hand from the spec and write it as a literal. Use `pytest.approx` for a float ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/assert.html)). For a mock, assert on what the code did with its result.

**Check details**: look for `assert f(x) == x` where `f` must change `x`, and for `return_value=v` followed by `assert result == v` on the same value. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.mock.html).

### ASSERT-03

**How to write**: inject or fake the clock and the id source before a snapshot comparison, or replace the value. Write a stored snapshot by hand from the source of the expected value. Run with no `--snapshot-update`. Sources: [github.com page](https://github.com/syrupy-project/syrupy).

**Check details**: read the single-run command and `addopts` for `--snapshot-update` and `--snapshot-update-new-only`. Read each `.ambr` file of an in-scope test for a time, a random id or an absolute path. A missing snapshot that fails the test is not a finding. Sources: [github.com page](https://github.com/syrupy-project/syrupy).

### RUN-01

**How to write**: add no `--reruns` to a command or to `addopts`, and no `flaky` marker. Sources: [pypi.org page](https://pypi.org/project/pytest-rerunfailures/).

**Check details**: `--reruns` in the command or in `addopts` is a finding, unless `--fail-on-flaky` is set. The same holds for `@pytest.mark.flaky(reruns=<n>)`. A loop in test code that runs a check again until it passes is also a finding. Sources: [pypi.org page](https://pypi.org/project/pytest-rerunfailures/).

### RUN-02

**How to write**: fake the clock (time-machine or freezegun), or replace the sleep function of the module with `monkeypatch.setattr`, or wait for the event (`Event.wait`, an awaited coroutine, a `join`). Sources: [time-machine.readthedocs.io page](https://time-machine.readthedocs.io/en/latest/usage.html), [github.com page](https://github.com/spulec/freezegun), [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/monkeypatch.html), [docs.python.org page](https://docs.python.org/3/library/threading.html).

**Check details**: look for `time.sleep`, `asyncio.sleep` with a delay above 0, and loops that wait until `time.time()` or `time.monotonic()` passes a value. Sleep forms also serve the sleep part of the group rule. Sources: [docs.python.org page](https://docs.python.org/3/library/time.html), [docs.python.org page](https://docs.python.org/3/library/asyncio-task.html).

### RUN-03

**How to write**: put the client behind a parameter and pass a fake, or patch it with `monkeypatch` or `unittest.mock.patch`. For a medium test, listen on `127.0.0.1` port 0. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/monkeypatch.html), [docs.python.org page](https://docs.python.org/3/library/unittest.mock.html).

**Check details**: look for `socket`, `urllib.request`, `http.client`, `requests`, `httpx` and `aiohttp` calls in test code. A patched client opens no socket. Sources: [docs.python.org page](https://docs.python.org/3/library/socket.html), [docs.python.org page](https://docs.python.org/3/library/urllib.request.html), [docs.python.org page](https://docs.python.org/3/library/http.client.html), [requests.readthedocs.io page](https://requests.readthedocs.io/en/latest/), [www.python-httpx.org page](https://www.python-httpx.org/), [docs.aiohttp.org page](https://docs.aiohttp.org/en/stable/).

### RUN-04

**How to write**: fake the slow I/O or time, shrink the work, or move the test to a group of a larger size.

**Check details**: use the timed run of [review.md](../review.md) with `-vv --durations=0`. Match each `call` duration line to an in-scope test case by its node id. A test case with no such line has no duration ([research trial](../../../docs/research/testing-python.md)).

### RUN-05

**How to write**: give a skip a reason: `@pytest.mark.skip(reason=...)`, `@pytest.mark.skipif(<condition>, reason=...)`, `pytest.skip("<reason>")` or `unittest.skip("<reason>")`. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/skipping.html), [docs.python.org page](https://docs.python.org/3/library/unittest.html).

**Check details**: look for a skip with no reason text and no comment on the line above, and for `skipif(True)` and `skipIf(True, ...)` of `unittest` ([docs.python.org page](https://docs.python.org/3/library/unittest.html)). A skip under a platform or version condition with a reason is not a finding ([docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/skipping.html)).

### PAR-01

**How to write**: bind to port 0 and read the port with `getsockname()` ([docs.python.org page](https://docs.python.org/3/library/socket.html)) or `server.server_address` ([docs.python.org page](https://docs.python.org/3/library/socketserver.html)).

**Check details**: look for a literal port in `bind`, a server constructor, a client URL to the local host, or a constant that a test uses.

### PAR-02

**How to write**: give each test its own state: `tmp_path`, `monkeypatch.setenv`, `monkeypatch.chdir` and `monkeypatch.setattr`, which are undone after the test. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/tmp_path.html), [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/monkeypatch.html).

**Check details**: look for writes to `os.environ` with no restore, `os.chdir`, module globals or class attributes that a test changes, fixed paths, and a session or module fixture whose state tests change. Sources: [docs.python.org page](https://docs.python.org/3/library/os.html), [docs.pytest.org page](https://docs.pytest.org/en/stable/reference/fixtures.html).

### GRP-01

**How to write**: put the test case where a recorded group selects it. Add no marker or name only to make a group select a test case: "Selection state for write" decides. For a small group use no file system, child process, database or sleep.

**Check details**: read each group command with the group selector table above. A group with an unreadable token is decided by the list command. Read `open`, `pathlib`, `subprocess`, database drivers and `tmp_path` for the I/O half of the rule, and the `RUN-02` sleep forms for the sleep half. Sources: [docs.python.org page](https://docs.python.org/3/library/functions.html), [docs.python.org page](https://docs.python.org/3/library/pathlib.html), [docs.python.org page](https://docs.python.org/3/library/subprocess.html), [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/tmp_path.html).

### DBL-01

**How to write**: write a fake by hand and assert on its state. Assert call order only when the order is the behavior.

**Check details**: look for `assert_has_calls`, `mock_calls` or `call_args_list` compared as an ordered list, where a fake or a state check would do. Sources: [docs.python.org page](https://docs.python.org/3/library/unittest.mock.html).

### NAME-01

**How to write**: put a new test file at the location of "Test location" in [write.md](../write.md), so it fits a recorded pattern. A pattern does not change the pytest config, so the config still decides what the default run collects ([docs.pytest.org page](https://docs.pytest.org/en/stable/explanation/goodpractices.html)).

**Check details**: compare the path of the file from the language root with each pattern that counts. `conftest.py` and a helper module with no test case are not checked.

## Design how-to

- Kinds: unit for pure logic; integration for a boundary or local I/O; property with Hypothesis for an invariant; snapshot with syrupy for a structured output. Sources: [hypothesis.readthedocs.io page](https://hypothesis.readthedocs.io/en/latest/reference/api.html), [github.com page](https://github.com/syrupy-project/syrupy).
- Sizes: a small test case uses no I/O and no real sleep; a medium test case may use `tmp_path` and loopback on port 0. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/tmp_path.html).
- Doubles: put I/O, the clock, the network and randomness behind a seam. A real collaborator first, then a hand-written fake, then `monkeypatch` or `unittest.mock`. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/monkeypatch.html), [docs.python.org page](https://docs.python.org/3/library/unittest.mock.html).
- Parallel safety: each test owns its temp folder and its port. Do not rely on test order.
- Flakiness: find the cause (shared state, the real clock, test order, a fixed port). Do not hide it with a rerun.
- Test points: the public functions and classes of the module and the system boundaries.
- Follow the runner of the repo: plain functions and `assert` for pytest, `unittest.TestCase` for unittest. Sources: [docs.pytest.org page](https://docs.pytest.org/en/stable/how-to/assert.html), [docs.python.org page](https://docs.python.org/3/library/unittest.html).

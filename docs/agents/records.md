# Records of the workflow audit

Each row names one record and the failure that it prevents. A failure is a crash resume, a mechanical check of a named rule, or an owner decision on record. A row with no such failure says "none found". The done report lists such a row as a follow-up for the owner. This table removes nothing.

## Ledger events

| Record | Failure it prevents |
| --- | --- |
| `round` | A review round that no one can prove ran: S3 reads the round counts and caps, XC reads the reviewer ids. It also lets a session resume after a crash at the right round. |
| `round-retire` | An out-of-order round that XC would fail for ever: it names the later round that replaces it. |
| `finding` | A finding lost after a crash. S3 fails on an open finding, L1 judges its type, S10 checks its quote. |
| `finding-amend` | A Blocking finding whose reason lacks its quote: L1 and S10 judge the reason in force. |
| `verdict` | A Blocking finding fixed with no second agent: S4 needs the verifier verdict. |
| `verdict-retire` | A verdict from a reused verifier that XC would fail for ever: it names the later verifier of the same finding that replaces it. |
| `status` | A finding that stays open or is closed with no record: S3 reads the status, and `ledger report` prints it for L3. |
| `extension` | A round past a cap with no owner decision: S5 needs the owner's words, or a `standing-extension` that it cites. |
| `standing-extension` | An owner approval of extra rounds given before any cap: S5 needs its AskUserQuestion answer and checks the limit per loop phase. |
| `extension-amend` | An extension that the owner's own answer does not back: S5 reads the latest amendment. |
| `size-approval` | A task above the small-task size with no owner decision: S5 and L5 need it. |
| `size-approval-amend` | A size approval that no owner answer backs: S5 reads the latest amendment. |
| `phase-commit` | A final round on the wrong diff: S6 needs the quality-phase commit, S11 the `/simplify` window. |
| `link` | A ticket with no plan-review proof: L6 reads the linked `plan-review-5.3` block. |

## Reports and files

| Record | Failure it prevents |
| --- | --- |
| Draft done report, `ledger report` block | A copy error between the ledger and the report. L3 compares the block with the current command output word for word. |
| Draft done report, summary and rulings | A claim that contradicts the evidence (L4), and a ticket with no skip ruling and no spec links (L6, form b). The rulings go to the owner in the PR body. |
| Verdict file | A PR with no audit: `audit record` writes the record that the `gh pr create` gate reads. |

## Checks of `audit check`

| Record | Failure it prevents |
| --- | --- |
| S1 | An edit in the main checkout instead of the worktree. |
| S2 | A task done with no run of the declared test command (local or CI). A diff of only `docs/**/*.md` files passes with no run, unless the repo declares `Doc tests: yes`. |
| S3 | An open finding, an unfixed superseding finding, or a capped loop with no extension. |
| S4 | A Blocking finding with no verifier verdict. |
| S5 | An extension, standing extension or size approval that no owner answer backs, or an extension past the limit of its standing extension. |
| S6 | A final round on a commit that is not an ancestor of HEAD. |
| S7 | A subagent or worker that did not run on a Sonnet model. |
| S8 | A commit that is not conventional, or that holds attribution. |
| S9 | A Bash command with a recursive delete. A call that a PreToolUse hook denied (every result is an error that starts with `PreToolUse:Bash hook error:`) never ran and is skipped. |
| S10 | A Blocking finding with no quote, or with a quote that is not in the evidence. |
| S11 | A quality phase with no `/simplify` call. |
| XC | A reviewer or verifier that is not a Sonnet subagent, or that started before the previous round. A reviewer whose transcript spans more than 1 hour. |

## Items that the auditor judges

| Record | Failure it prevents |
| --- | --- |
| L1 | A finding with the wrong type for its evidence. |
| L2 | A review phase on the wrong diff, or a skipped phase with no reason. |
| L3 | A done report that differs from the ledger. |
| L4 | A done report claim that the evidence contradicts. |
| L5 | A task that took the small-task path with a diff above the approved size. |
| L6 | A ticket with no spec link and no plan-review rounds. |

Follow-ups for the owner (rows with "none found"): none found in this review.

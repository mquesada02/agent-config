# Always use the following rules

## 0. Priorities

Correctness comes before simplicity. Correctness means a sound design: no hidden coupling, no temporary fixes, and no weaker security.
- Sections 2 and 3 apply only between options that are equally correct. A root-cause fix may add code, add an abstraction, or touch lines outside the request.
- Never add a temporary fix or workaround without the user's approval. If approved, mark it in the code with a comment that says why it is temporary.
- When you recommend an option (for example with AskUserQuestion), recommend the most correct one, and state what it costs compared with the simpler one.
- Scope does not grow: "no features beyond what was asked" still applies.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask. (Narrowed for the workers of section 7 "Rulings".)
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask. (Narrowed for the workers of section 7 "Rulings".)

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Prototyping

If you're unsure if something works, or you want to do a cheap test before providing a solution, use /mattpocock-skills:prototype

## 6. Code review

After implementing code, always run this review loop. Every phase of the loop has a round cap, so the loop always ends.

The loop session is the session that runs this loop: the main session, or the worker in section 7 step 5.5.

Finding types:
- **Blocking**: a bug, a logic error, a missing case, a spec mismatch, weaker security, hidden coupling, or an unapproved temporary fix. Each Blocking finding needs its evidence:
  - A spec mismatch: the quoted spec line. A spec mismatch is always Blocking, whatever the reviewer called it.
  - Weaker security, hidden coupling or an unapproved temporary fix: these break section 0. Their evidence is the quoted code and the section 0 rule.
  - A false statement in a document is a bug, so it is always Blocking. Its evidence is the quoted statement and the fact that contradicts it.
  - Any other Blocking finding: a concrete failure, that is, an input or state and the wrong result.
  A finding without its evidence is Minor. Ask the reviewers for this evidence in their brief.
  The audit does not judge the evidence of a rejected Blocking finding, that is, one whose latest `status` is `rejected` and, in a code-review loop, that also has a `rejected` verdict (a plan-review loop has no verifier, so there the status is enough), but its `finding` event still needs `--quote`, because the finding is written before its verifier answers.
- **Minor**: everything else (cosmetic, naming, style, smells, judgement calls).

The loop session decides the final type.

Roles. The agent that reports a finding never fixes it, so a second agent checks each finding first:
- **Reviewers** (the /mattpocock-skills:code-review subagents) report findings. They do not fix. They are read-only toward remote state: the hook `~/.claude/hooks/subagent-readonly/block_subagent_writes.py` denies their remote-write commands (`gh` writes, `git push`, `terraform apply`, `aws` writes). A reviewer that needs such a command reports the need as a finding.
- **Verifier**: one Sonnet subagent per Blocking finding. It confirms the failure from the code (a failing test, a traced path, or a quoted line), or it rejects the finding. The loop session marks a rejected finding as rejected in the ledger.
- **Fixer**: the loop session. For each confirmed Blocking finding:
  1. Write a test that reproduces it, where the change can be tested.
  2. List the callers and the tests that the fix can affect.
  3. Apply the smallest fix.
  4. Run the affected tests.

Reviewer rules. The loop session puts these rules in the brief of every code-review reviewer (this section and section 7 step 5.5):
- **Two reviewers stay.** The Standards axis and the Spec axis are two reviewers in every round, also on a small diff. Do not merge them.
- **Written rules only.** A reviewer reports no note that no written rule backs (`CLAUDE.md`, including the Blocking types of this section, an ADR in `docs/adr/`, a repo doc, or the spec of the task). The Standards axis reports broken written rules only. Example: "this name is long" is skipped; a broken rule of `CLAUDE.md` is reported. A Blocking finding keeps its evidence rule above.
- **No cap on findings.** A reviewer reports every finding that a written rule backs. No number limits Minor or Blocking findings.
- **Spec gaps are Blocking.** A test that does not check what its spec line says, or a spec case, ruling or scope line with no test, is a spec mismatch. A reviewer reports it as Blocking with the quoted spec line.
- **Sibling check.** For each new deny, guard, alarm, log group, check or runbook block, the Standards axis finds its siblings outside the diff (the existing blocks of the same kind for the same resource) and compares their verbs, resource forms, guards and tests. A difference with no stated reason is a finding.
- **Spec conflicts.** A spec decision that conflicts with a written rule of `CLAUDE.md`, an ADR or a repo doc is a finding. The Spec axis quotes both lines. It is Blocking with both quotes as evidence.
- **Not run.** A reviewer that fails or returns no report, or that ran longer than 1 hour (from its first to its last user or assistant entry of its transcript) even when it returned a report, is "not run", never a reviewer with zero findings. The loop session starts it again before it writes the `round` event. The `round` event lists only reviewers that reported.
- **One Bash call per response.** The loop session also puts this rule in the brief of every reviewer and verifier. A hook rewrites each Bash call, and in auto mode every rewritten call after the first one in a response is refused with "no verdict". After 3 refusals in a row, auto mode stops the session at a prompt that only a person can answer. So send each Bash call in its own response. When a call is refused with "no verdict", resend it exactly as the refusal quotes it, alone in the next response.

Ledger: the loop session keeps one findings ledger per task. It writes the ledger only through `python3 -I ~/.claude/hooks/workflow-audit/audit ledger <event> --worktree <path> ...` (the `audit ledger` command), which rejects a malformed event at once. The event kinds are:
- `round`: each review round, with its loop, phase, round number and reviewer agent ids. Each reviewer id is a subagent of the loop session, or of another registered session that touches the same worktree (a successor may record the round of its predecessor's reviewers); `audit ledger` refuses another id (exit 2, nothing written), so write the `round` event only after its reviewers ran.
- `round-retire`: retires an out-of-order round n (a round whose reviewer started before the previous `round` event of its loop), with `--loop`, `--phase`, `--round <n>` and `--by <m>`, where round m is a later round of the same loop phase that you ran in the correct order. `audit ledger` refuses it (exit 2, nothing written) when round n or round m is missing, when m is not after n, or when n is retired already. XC then skips the "started before the previous round" check of round n only when round m passes that check on its own. Every other XC check of round n still runs, the findings of round n stay on the ledger, and the cap of the phase still counts round n. Without a `round-retire` event an out-of-order round cannot be repaired.
- `verdict-retire`: retires the `verdict` of a verifier that started before the previous `round` event of its loop (for example a verifier of an earlier round that you reused), with `--finding`, `--verifier <old agent id>` and `--by <new agent id>`, where the new verifier is a fresh one that wrote a later `verdict` for the same finding. `audit ledger` refuses it (exit 2, nothing written) when the ledger holds no verdict of that finding from the old verifier, when no verdict of that finding from the new verifier comes after it, when the new verifier is the old verifier, or when that verdict is retired already. XC then skips the "started before the previous round" check of the retired verdict only when the new verifier passes that check on its own. Every other XC check of the retired verdict still runs, and both verdicts stay on the ledger. Without a `verdict-retire` event a reused verifier cannot be repaired.
- `finding`: each finding, with its id, `file:line`, type and a one-line reason. Every Blocking finding, in every loop, needs `--quote`. In a code-review loop it is the quoted spec line for a spec mismatch (for a spec conflict one of its two quoted lines, with both in the reason), the quoted code for a section 0 break, the quoted statement for a false statement in a document, and for any other Blocking finding the sentence of the reviewer that states the concrete failure. In a plan-review loop it is the line that the finding rests on (section 7). The quote must be in the reason and, unless the finding is raised, in what that round's reviewers wrote; `audit ledger` refuses a finding without it. `--raised` marks each Blocking finding that the loop session raises itself, that is, one that no reviewer of the round reported as Blocking with that quote: a raise of section 7 step 3 (c), a section 6 spec mismatch, or any other Blocking finding that the loop session finds in a code-review loop. It needs `--quote`, which is not matched against the reviewers. For the first two cases the quote comes from the map or the spec. For the third case the quote is the evidence that section 6 names for its type: the quoted code, the quoted statement, or the sentence that states the concrete failure. A raised finding of a code-review loop still needs its verifier and its `verdict` event, as every Blocking finding of that loop does. The plan-review loops keep their own rule: they have no verifier. `audit ledger` refuses a Minor finding whose reason holds spec-gap wording (for example "spec says" or "no test") unless the event has `--not-spec-gap "<why>"`, the reason why it is no spec mismatch; the report shows that reason, and the auditor can still fail L1 on it.
- `finding-amend`: repairs the reason of an existing finding, with `--id`, `--reason`, `--quote` and `--raised`. It follows the same quote rule as `finding` (every Blocking finding needs `--quote`), with the loop, phase and round of the original finding, and each amendment states its own `--raised` mark. The latest amendment is in force; the original and every amendment stay on the ledger. The type, loop, phase, round, location and status never change.
- `verdict`: the result of a verifier for a Blocking finding, with the verifier agent id.
- `status`: a finding becomes fixed, deferred, rejected or superseded, with `--finding`, `--status` and `--loop`. `--loop` is required and must be the loop of `--finding`: `audit ledger` refuses a status event of another loop (exit 2, nothing written), so a later loop cannot change a finding of an earlier loop. A finding is open until a `status` event closes it. `--status superseded --by <B>` closes a mistyped finding A in favour of the finding B of the same loop. `audit ledger` refuses it unless A is Minor, B exists, B is Blocking and B is not A. Audit item L1 and S3 accept it only when B is closed as fixed. The done report lists A as superseded, not as deferred.
- `phase-commit`: the SHA of the commit made at the start of the quality phase.
- `extension`: the owner's approval of extra rounds of one loop phase, with the loop, the phase, the rounds (1 to 5) and the owner's own words as the quote, or `--standing <n>` (a `standing-extension` that backs it) in place of the quote. One owner answer backs one `extension` event: ask one question per loop phase.
- `extension-amend`: backs an earlier `extension` again, for example one that no owner answer backs, with `--extension` (its number, counted from 1) and a new owner answer as `--quote`. S5 backs that extension with the latest amendment: an unused answer that holds the new quote, after the capped round and not after the amendment. The loop, phase and rounds never change.
- `standing-extension`: the owner's approval, given before any cap, of extra rounds for every review loop of one worktree, with `--rounds` (1 to 5, the limit per loop phase) and the owner's own words as `--quote`. The session asks with AskUserQuestion, puts the rounds in the question as a whole number, and records the chosen answer as the quote. S5 checks that the quote is in an AskUserQuestion answer at or before the event, to a question that names `--rounds`, and that one answer backs one `standing-extension`. An `extension` event cites it with `--standing <n>` (its number, counted from 1) in place of `--quote`. S5 passes it while the rounds of all extensions that cite it, for that loop phase, add up to at most its `--rounds`; a later extension of the same loop phase fails S5. It covers the ledger of the worktree that holds it, and no other worktree.
- `size-approval`: the owner's approval of a larger diff on the small-task path (section 7 Exception), with the approved size as `--lines` and the user's own words as `--quote`. The session asks with AskUserQuestion, puts the approved line count in the question as a whole number, and records the chosen answer as the quote. S5 checks that the quote is in an AskUserQuestion answer at or before the event, to a question that names `--lines`, and that one answer backs one `size-approval`.
- `size-approval-amend`: backs an earlier `size-approval` again, for example one that its question does not back, with `--approval` (its number, counted from 1) and a new owner answer as `--quote`. S5 backs that approval with the latest amendment: an unused answer that holds the new quote, to a question that names `--lines`, after the original event and not after the amendment. The `--lines` never change.
At a cap, the session that asked the user and got the approval writes the `extension` event (for a worker, the coordinator), with `--worktree` as an absolute path (never `~` or `$HOME`) and the owner's own words as the quote. The session that asks the owner and writes the `extension` event asks in its own terminal with AskUserQuestion, also when the owner routes other questions through a coordinator. A relayed answer does not count for S5. The session may also tell its coordinator. If an extension was written with a relayed quote, ask again in the own terminal and write an `extension-amend` event with the new answer.
The session may skip the cap question only when a backed `standing-extension` of this worktree has rounds left for that loop phase: it then writes the `extension` event with `--standing <n>` and lists that extension in its done report. Without such a standing approval, the one-answer-per-extension rule above applies.
The loop session also keeps a copy of the entries in the scratchpad, and gives that copy to every reviewer. A finding that matches a ledger entry is not new. Reviewers do not report rejected or deferred entries again, unless they add new evidence.

1. **Correctness phase.** Run /mattpocock-skills:code-review. Confirm each Blocking finding with a verifier, then fix each confirmed one. Record the Minor findings in the ledger. Every round reviews the full diff. Reviewers report only findings that are new to the ledger. Done after one round with no new confirmed Blocking finding. Cap: 5 rounds.
2. **Quality phase (once).** Commit with /smart-commits first, so step 3 has a fixed point. Sort the open Minor findings into two groups:
   - Apply: a change in one file, with no behavior change and no public interface change.
   - Defer: every other Minor finding. Mark it deferred in the ledger.
   Apply the first group in one pass, then run the tests. If a test fails, revert the applied changes one at a time until the tests pass. Mark each reverted finding deferred, and each kept finding fixed. Then run /simplify once, in a response after the `phase-commit` write returned (audit check S11 needs this call between a `phase-commit` event and the first final round after it) and run the tests again. Revert each /simplify change that breaks a test. To repair a skipped or misordered /simplify: write a new `phase-commit` event for the current HEAD, check that the write succeeded, call /simplify, then run a final round (step 3) on the diff since that commit.
3. **Final phase.** Run one /mattpocock-skills:code-review round on the diff since the commit made at the start of step 2. Only confirmed Blocking findings fail a round. Mark each new Minor finding deferred. Confirm and fix each Blocking finding as in step 1, then repeat this step. Each repeat reviews the diff from that same commit, which now includes the fixes. If the base branch moves after the quality-phase commit, rebase, record the rebased commit with a new `phase-commit` event, and run one more final round when its patch-id differs. Done after one round with no confirmed Blocking finding. Cap: 3 rounds.
4. **Report.** List the deferred Minor findings for the user. Leave them unfixed in this task, because fixing them would reopen the review. After the merge, the filer that section 8 names files them as an issue.
5. **Audit.** Before you tell the user that the task is done, write the draft done report to your scratchpad. After your last ledger event, run `python3 -I ~/.claude/hooks/workflow-audit/audit ledger report --worktree <path>` and put its output in the draft done report word for word. That block holds the round counts of each loop phase and the id, type, location and status of each finding (fixed, deferred, superseded, rejected), so the draft done report lists the deferred Minor findings through it. Add the summary and the rulings by hand; do not write the block from memory. A ledger event written after the block makes L3 fail, so run the command again. After your last commit, run the declared test command alone, exactly as written, in the root folder of the worktree. Nothing goes before it except allowed `cd` or `git` steps joined by `&&`, and nothing goes after it. A background run (`run_in_background`) with no redirect counts. Instead of typing the declared command, you may run `python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree <path>` in the same alone form, with `<path>` as the literal absolute path of the worktree (S2 reads the command text and expands no shell variable such as `$PWD`). Push the branch. Then start the auditor subagent (Sonnet, section 9) with the brief `~/.claude/hooks/workflow-audit/auditor-brief.md`. Give it the worktree path, the path of the draft done report, the path of the verdict file and the PR target (the base branch of the PR). The subagent runs `audit check`, judges L1 to L6 and runs `audit record`. On a pass, open the PR with `gh pr create` (section 8), then report done. On a fail, report each failed item with its evidence and ask the user. Do not fix the failed items yourself. The user can override a failed audit by running `! gh pr create` themselves. A worker of section 7 step 5 does not run this step: the coordinator audits it. A task outside a git repo is not audited. A task in a local-only repo (a git repo with no remote) runs steps 1 to 4 with the ledger, and is not pushed, audited or opened as a PR; the session reports the `audit ledger report` block to the owner. Docs-only exception: when every file that the branch changes is a Markdown file under `docs/` (`docs/**/*.md`, so not `README.md`), and the `### Test command` section of the repo does not hold the line `Doc tests: yes`, the test run is not needed and S2 passes without it. A repo whose test command reads docs declares that line in the `### Test command` section, outside the fenced block.
6. At any cap, stop. Send the user the open findings and the round counts, and ask how to continue.
7. If you're unsure of anything, ask the user. (Narrowed for the workers of section 7 "Rulings".)

## 7. General workflow for any task

**Steps are authorized in advance**: the owner authorizes every step of sections 6, 7 and 8 in advance, including the outward-facing ones: issues, comments, PRs, pushes, worker dispatch, and the post-merge issue filing and cleanup. After a step ends, the session starts the next step at once, in the same turn. The session stops only at a stop that this file defines: a question for the owner (grilling, an `ask`, an ask condition of the "Rulings" rule), a cap, a failed audit, the stops of section 8 before a merge command (a merge conflict, a failed CI run, and no CI run within about 10 minutes), a `!` command that the owner must run (for example a merge that auto mode blocks), confirmation before a destructive action, and every other place where this file says to stop or to ask the owner (for example sections 10, 11, 14 and 16). The post-merge cleanup command (`~/.claude/hooks/worktree-cleanup/cleanup`) is not a destructive action for this rule: it is the authorized cleanup path of sections 8 and 13, so the session runs it without asking. The `--closed-unmerged` form drops unmerged work, so the session asks the owner with AskUserQuestion before it runs it. The `--abandon` form drops a never-pushed branch from the disk, so the session asks the owner with AskUserQuestion before it runs it. The session does not end a turn by asking the owner to continue. A "next action" line for the owner (for example from an output style) names an owner action only when one of those stops applies; otherwise the session does the next step itself. This authorization does not cover a merge, a destructive action, a force push, or any action that a hook or the permission mode denies.

**Note**: _grilling_ refers to the /mattpocock-skills:grilling skill, already included in the /mattpocock-skills:wayfinder skill.

**Grilling in batches** (steps 1, 2 and 5.1): grilling sends one batch per round, in one `AskUserQuestion` call. A batch holds at most 4 questions, ranked with the most important first. Each question puts its recommended answer first, with "(Recommended)" in its label, and the owner accepts it by choosing that option. A question that depends on an earlier answer, or a real uncertainty beyond the first 4, goes in the next round: it is asked later, not dropped. Skip a question that the code, the docs or the request answers, and decide mechanical choices without asking. A worker sends the same batch in one Orca `ask` to the coordinator; the coordinator asks the owner with one `AskUserQuestion` call and sends all answers back in one `reply`. This rule cancels the grilling skill sentence "Ask the questions one at a time, waiting for feedback on each question before continuing.", so a plugin update cannot bring it back. It covers only grilling: caps, failed audits, size approvals and extensions keep their own rules.

**Rulings** (steps 5.1 to 5.5, and the main session when it runs a ticket of step 4 itself; other sessions keep the rules of sections 1 and 6): the worker decides each choice that the spec, the map, the ticket or the repo already settles. It does not ask or grill for that choice. For each such decision it writes one line `Ruling: <what>, <why>, <cost if wrong>`, and it lists every ruling in its `worker_done` report (a main session: in its done report and the PR body). The coordinator passes the list to the owner with the PR report. The worker sends an `ask` only when one of these holds:
- (1) The action is irreversible.
- (2) The action is security-sensitive.
- (3) The action has an effect outside the worktree.
- (4) The spec is so broken that every path is a guess.
- (5) The choice would add a temporary fix or workaround, add hidden coupling or weaken security (section 0), so it is an ask, not a ruling.
- (6) The spec has several defensible readings that change what gets built (section 1: "present them - don't pick silently").
Review caps and failed audits still stop the worker, as section 6 steps 5 and 6 say. This rule narrows section 1 ("If uncertain, ask."), section 6 item 7 and the step 5.1 grilling for these workers: they no longer ask or grill for what the spec and the repo settle.

**Exception:** for small tasks (estimated under ~150 changed lines, tests included), skip steps 1–5: implement directly, then run the section 6 review loop. Judge this once, for the whole task, before step 1. When the user approves a larger task for this path, the session asks with AskUserQuestion, with the approved line count in the question, and writes a `size-approval` event (section 6) with the approved size and the chosen answer as the quote. Once tickets exist, every ticket of step 4 (the tickets that `/mattpocock-skills:to-tickets` made from a map) runs steps 5.1 to 5.5, even a small one, except that steps 5.2 and 5.3 run only when the ticket changes or adds a decision that the general spec does not hold (step 5.1). A single ticket filed to track a small task is not a ticket of step 4: it follows the small-task path.

**Small-task dispatch**: a session that holds several independent small issues, each open, labeled `ready-for-agent` and holding an agent brief, may run one worker per issue in parallel, with no map, spec or tickets. The pre-dispatch audit is not needed for it, and `orchestration worker-start` keeps its rule.
- Record step, once per issue: `python3 -I ~/.claude/hooks/workflow-audit/audit record --small-dispatch --issue <n> --worktree <absolute path>`. For a repo whose tracker is Linear, `--issue` takes the Linear key (for example `ENG-42`) and the step reads the ticket with `orca linear issue <key> --comments --json`. It checks with `gh` reads (or that Linear read) that the issue is open, has the label `ready-for-agent` and has a triage brief comment (a comment that starts with the triage header and holds "## Agent Brief"). Any read failure refuses. Then it writes a local record for this session.
- Normal form, two commands with the record step between the two commands: `orca worktree create --branch <type>/<description> --issue <n> --no-parent`, then `orca agent launch --agent claude --model sonnet --worktree path:<absolute path> --prompt <text>`. The git base of the worktree is the development branch, as section 10 says: add `--base-branch <development branch>` to the create command when the development branch is not the repo default base.
- One-command form: `orca worktree create --branch <type>/<description> --issue <n> --agent claude --model sonnet --prompt <text>`, after the record step for `<n>`, with the same git base rule (the development branch, and `--base-branch <development branch>` when it is not the repo default base, as section 10 says). The new worktree does not exist yet, so give the main checkout of the repository as `--worktree` in the record step: it reads only the origin URL (a GitHub issue only), and the create gate checks only `--issue` or `--linear-issue`.
- The dispatch gate denies an `orca agent launch`, and an `orca worktree create` with `--agent` or `--prompt`, unless the session has a passing pre-dispatch record or a small-dispatch record. The create needs `--issue <n>`, or `--linear-issue <key>` (a Linear key or a Linear URL of that key), and a record for `<n>` or for the key. The launch needs `--worktree path:<absolute path>` and a record for that path. Any other selector is denied.
- Each worker runs the section 6 review loop and its own audit (section 6 step 5), opens the PR, and reports to the coordinator with a message. The coordinator checks the PR and gives the owner the merge command.

**Specs and tickets:** publish them to the issue tracker that /mattpocock-skills:setup-matt-pocock-skills configured for the repository. If none is configured, ask the user.

When implementing any task, you must do these steps in the corresponding order:

1. /mattpocock-skills:wayfinder to create a general map for the task.
2. /mattpocock-skills:to-spec after grilling the user, for the general spec.
3. Review the spec with `/plan-review spec general` (its inputs: the spec, the map, the map's resolved decision tickets, and the user's request as a link plus a word-for-word quote). Run the plan-review loop below. The main section 7 session applies every fix to the spec issue body, before any dispatch.
Plan-review loop:
The loop session is the session that runs this loop: the main section 7 session, or the worker in step 5.3. It keeps a findings ledger, as in section 6, with the loop name `plan-review-3`, `plan-review-4.1` or `plan-review-5.3`, and gives its path to `/plan-review`. Each Blocking finding quotes the line it rests on and states what breaks. The loop session writes the quote with `--quote` (required for every Blocking finding) and a finding that it raises itself with `--raised`. The loop session repairs a finding whose reason lacks its quote with `finding-amend`. The loop session confirms a Blocking finding when its quoted line supports it. Otherwise, the loop session marks it rejected in the ledger and does not fix it.
(a) Run the correctness phase and fix each confirmed Blocking finding, until 1 round has no new confirmed Blocking finding. Record the Minor findings. Cap: 5 rounds. At the cap round of a spec loop, apply the spec cap rule below.
(b) Apply the recorded Minor findings once.
(c) Run the final phase on the document as changed by (a) and (b). Only confirmed Blocking findings fail a round. The loop session raises a Minor finding to Blocking when it contradicts a decision on the map, or when it shows a requirement that no test can check. For a raised finding, the loop session quotes the map decision or the untestable requirement as its evidence. Fix each confirmed Blocking finding and repeat (c). Mark each new Minor finding in (c) deferred. Do not apply it. Done after 1 round with no confirmed Blocking finding. Cap: 3 rounds. At the cap round of a spec loop, apply the spec cap rule below.
(d) When the loop ends, list the deferred Minor findings for the user, and the rows that the spec cap rule added to the Edge cases table. At any cap, stop and ask the user, with the open findings and the round counts, except where the spec cap rule ends the phase.
Spec cap rule (the spec loops `plan-review-3` and `plan-review-5.3`, in phase (a) and in phase (c); the ticket loop `plan-review-4.1` is not covered): at the cap round of such a phase, the loop session fixes each confirmed Blocking finding of that round as one row of an "Edge cases" table in the spec. A row holds an input or state, the expected result and the finding id. The loop session writes no new prose for these findings, marks each one fixed in the ledger, runs no further round of that phase and asks no owner question. After the cap of (a), the loop goes on to (b) and (c). After the cap of (c), the loop ends. A confirmed Blocking finding that cannot be stated as a testable row (for example a contradiction with a decision on the map, or a requirement that no test can check) is not covered: the session stops and asks the user, as in (d). The owner can still approve extra rounds with an `extension` event, but the session does not ask for them when every finding of the cap round fits the table. The implementation (step 5.4, or the implementer of the spec) adds one test per row of the table. The section 6 review checks this on its spec axis: a missing test for a row is a spec mismatch, so it is Blocking.
This loop differs from section 6 on purpose in two ways. It has no `/simplify`: step (b) only applies the recorded Minor findings. It has no verifier subagent: the quoted line is the evidence, and the loop session confirms it. So the loop session confirms the findings that it raises in (c) itself.
4. /mattpocock-skills:to-tickets after creating the general spec. Each ticket carries its acceptance criteria, each one testable, and links to the general spec sections that it implements.
4.1. Review the tickets with `/plan-review tickets` (its inputs: the general spec and the ticket issues, each as a link). A ticket without testable acceptance criteria or without its spec links is a Blocking finding of `plan-review-4.1`. Run the same plan-review loop as in step 3. The main section 7 session applies every fix in the tracker (edits to the ticket issues and their blocking edges, and any creation, split, merge or closing of ticket issues), before any dispatch.
The step 3 and step 4.1 plan-review loops run in one worktree, because the audit reads only the ledger of the worktree that it names. The cleanup of that worktree waits until the pre-dispatch audit passes.
5. For each one of the created tickets, create its worktree as section 10 says (`orca worktree create --branch <type>/<description> --parent-worktree <your own worktree>`), then dispatch an Orca worker (see section 11) into it with `worker-start --worktree path:<that path>`. A ticket of a chain follows the chain rules below this list. The worker executes each of these steps, except that steps 5.2 and 5.3 run only on the condition of step 5.1:
5.1. run /mattpocock-skills:wayfinder to get an overview of the map, grilling the user again if needed (only on an ask condition of the section 7 "Rulings" rule). Then decide whether the ticket changes or adds a decision that the general spec does not hold. If not, skip steps 5.2 and 5.3, write the ruling `Ruling: skip steps 5.2 and 5.3, <why>, <cost if wrong>` and list it in the `worker_done` report. If yes, run steps 5.2 and 5.3.
5.2. run /mattpocock-skills:to-spec to generate a specialized spec of that ticket. The ticket spec holds only the new or changed decisions and links to the general spec for the rest.
5.3. Review the spec with `/plan-review spec ticket` (its inputs: the spec, the ticket and the map). Run the same plan-review loop as in step 3. The worker applies every fix to the spec issue body.
5.4. After the plan-review loop ends, or after step 5.1 when steps 5.2 and 5.3 were skipped, run /mattpocock-skills:implement to implement the spec. When steps 5.2 and 5.3 were skipped, implement the ticket from its acceptance criteria and the linked general spec sections. Do not go off-topic of the ticket spec, or of the ticket and its linked general spec sections when steps 5.2 and 5.3 were skipped; you only have to implement it on this step.
5.5. Review the implementation of the spec with subagents using the axes from /mattpocock-skills:code-review. Use the same logic described on section 6 of this document.
5.6. Push the branch. Put the branch name, the worktree path and the list of rulings in the `worker_done` report. When steps 5.2 and 5.3 were skipped, also put the ticket's links to the general spec sections there, as one line `Spec sections: <link 1>, <link 2>`. Do not open the PR: the coordinator opens it after the audit.
- A ticket is dependent when it has a blocking edge to or from another ticket of step 4. A chain is a set of tickets that blocking edges connect, directly or through other tickets. A ticket that is not dependent is independent.
- Step 5 dispatches one worker per independent ticket, as above, and one worker per ticket of a chain, started one after the other. A chain runs its tickets in blocking order, an order that puts each ticket after the tickets that block it.
- A chain runs one ticket at a time, because `worker_done` settles the Dispatch of a worker, so one worker cannot report a second ticket. For the first ticket, and after the owner merges the PR of each ticket, the coordinator creates the child worktree of the next ticket as section 10 says, based on the new tip of the development branch (section 10), and starts a new worker in it with `worker-start --worktree path:<that path>`. The spec of that worker is the chain brief: the current ticket, the tickets that the chain already merged (with their PR links), and the tickets still to come.
- Each chain worker runs steps 5.1 to 5.6 for its one ticket, with absolute paths, and ends with `worker_done`. The coordinator audits it and opens the PR, as for an independent ticket. After the merge and the post-merge filing of the deferred Minor findings (section 8), the coordinator runs the cleanup command of section 8 for the worktree of that ticket, as for any other ticket.
- A failed audit or a merge conflict of one ticket stops the chain. The coordinator reports to the owner and does not start the worker of the next ticket until the owner decides.

After starting step 5, the original session acts as a **coordinator** of the Orca workers it dispatched.
When a `worker_done` arrives, the coordinator audits the ticket as in section 6 step 5, on the branch and the worktree that the worker reported. This replaces the manual evidence check. After a pass, the coordinator opens the PR with `gh pr create`. For a ticket that skipped steps 5.2 and 5.3, the draft done report copies the skip ruling and the `Spec sections:` line of the `worker_done` report, each as its own line. On a fail, it reports each failed item with its evidence to the user and asks. After each `worker_done`, the coordinator also runs `~/.claude/hooks/worktree-cleanup/list-owned`, a read-only list of the worktrees that it owns and of the orphans. It never claims an orphan: the owner removes it with the `cleanup --skip-ownership` command that the list shows.
Before the first dispatch, the main section 7 session runs the pre-dispatch audit of its step 3 and 4.1 plan-review loops. It starts the auditor subagent with the pre-dispatch variant of the brief, which runs `audit record --pre-dispatch --worktree <path> --map <issue> --llm <file>`. It gives it the PR target (the base branch of the PR) with the worktree path and the map issue. `--map` takes the map's GitHub issue number or its Linear key (for example `ENG-42`). This replaces the manual step 4.1 evidence check. A hook blocks `orchestration worker-start` until this audit passes; a plain `worker-start --retry-of` for a worker handover is exempt, and so is a plain `worker-start --worktree path:<absolute path>` into a worktree on a `research/*` branch (section 8), but a wrapped form such as `bash -c` is not. A context-handoff successor of the main session runs the audit again before its next dispatch. On a fail, it reports each failed item with its evidence to the user and asks.
A worker has no direct channel to the user. To ask the user (grilling included), it must send an Orca `ask` to the coordinator and wait for the `reply`. The coordinator must ask the user and send the answer back to that worker as the `reply`. To list something for the user, it puts the item in its `worker_done` report, and the coordinator passes it on.
A worker never ends its turn while an `ask`, a background test run or a CI watch is open. It waits on them in the foreground (a blocking wait with no short timeout), or it keeps working on parts that they do not touch.
A worker follows the reviewer rule "One Bash call per response" (section 6): it sends each Bash call in its own response, and it resends a call that auto mode refuses with "no verdict" exactly, alone in the next response.
After every `reply` to a worker, the coordinator reads the worker's terminal and confirms that a new turn started. If not, it sends the answer or a wake prompt to the terminal (the Orca terminal send command with submit and wait), and checks again.

## 8. Git contribution

Every task in a git repo ends with a PR, opened with `gh pr create` after a passing audit (section 6 step 5). A hook blocks `gh pr create` until a passing audit record exists for the pushed commit. Only the user may override a failed audit, by running `! gh pr create` themselves. Never do it from the session.
Exception: in a local-only repo (a git repo with no remote) the task ends at a commit on a `<type>/<description>` branch, with no push, audit or PR, and the owner merges the branch locally.
The PR body lists the deferred Minor findings (the Minor lines with the status `deferred` in the `audit ledger report` block of the draft done report) and the rulings of section 7.
Never add Claude Code attribution to commits, PRs or comments. The `attribution` setting already blanks it; remove any that still appears.
When committing code, you must use the /smart-commits skill.
When merging a PR, follow these rules:
- if **base** is `develop` or `main`, you must squash-merge the PR
- if not, create a merge commit 

A research branch is named `research/<description>`. Its findings are not throwaway: they reach the base branch through the same path as code. The base is `develop` when the repo has one, else `main`. A research subagent cannot push, so the session that started the research (the wayfinder session or a coordinator) commits the findings as `docs/research/<description>.md` on that branch in its own worktree. That session then runs the section 6 review loop, the audit and the PR (section 6 step 5). The owner squash-merges the PR. After the merge, the cleanup rule below applies. This rule covers only `research/*` branches. A research branch that changes only `docs/**/*.md` files needs no test run: the docs-only exception of section 6 step 5 applies.

Before you give the owner the merge command, check that the CI result of the PR is still valid. Skip this check when the PR has no CI checks. Follow these steps:
1. Fetch the base branch and the PR head: `git fetch origin <base> pull/<n>/head`. The fetch brings the PR head into the local clone, so a tested head that was on the PR branch is there for step 3.
2. If no run exists for the PR, go to step 6.
3. Find the head that the last CI run of the PR tested. First check that the tested head is in the local clone: `git cat-file -e <tested head>^{commit}`. If it is missing (for example after a force push), the CI result is stale: go to step 4. If it is there, check the base tip: if the base tip is an ancestor of that head (`git merge-base --is-ancestor <base tip> <tested head>`), go to step 6. If it is not, check whether the base side brings a file change: when `git merge-base --all <tested head> <base tip>` prints exactly one line and `git diff --quiet <tested head>...<base tip>` exits 0, go to step 6. The merge of the PR then gives the tree that CI tested (for example the merge commit of an earlier git-flow release exists only on the base). Otherwise, go to step 4.
4. If the base tip is not an ancestor of the tested head, or the tested head is stale, merge the base into the PR branch: `gh api -X PUT repos/<owner>/<repo>/pulls/<n>/update-branch`, or `git merge` of the fetched base and a push. `gh pr update-branch` may not exist in the installed `gh`. After the REST call, find the worktree of the PR branch with `git worktree list` (match the branch name). In that worktree, run `git pull --ff-only origin <PR branch>`, so that it holds the new PR head. This needs no upstream on the branch.
5. On a merge conflict, give no merge command: report the conflicting files to the owner and ask how to go on. Do not resolve them on your own.
6. Wait for the CI run on the head with a blocking `gh pr checks --watch`, not a poll loop. If no run appears for the head within about 10 minutes, tell the owner and stop.
7. If the run fails, give no merge command: report the failing check with its link to the owner and ask how to go on. Do not fix it on your own.
8. If you merged the base in step 4, run the section 6 step 5 audit again on the new head only when one of these holds: the merge had a conflict, or was a local `git merge` instead of the update-branch call; the new head is not a merge commit whose first parent is the audited head and whose second parent is the fetched base tip (so the branch holds another commit after the last passing audit); the repo declares no `CI check:` line in its `### Test command` section; or the declared CI check is not green on the new head. Otherwise the green declared CI check on the new head (step 6) is enough, and the audit record and the done report stay the ones of the audited head, so the done report and the PR body need not name the update-branch merge.
9. Give the merge command only after the run is green and, when step 8 requires a new audit, the audit passed.

Never rebase a PR branch for this: a rebase rewrites audited commits and needs a force-push.

After the merge and before the cleanup, file the deferred Minor findings of the PR as one issue. For a main-session task, the session that ran the section 6 review loop files it. For a worker's PR, the coordinator files it, from the `worker_done` report. The issue links the PR, lists each finding as a numbered item, and holds the line "Each item needs a triage decision: fix, or accept with a reason." Its labels are `needs-triage` plus `bug` or `enhancement`. File no issue when the PR has no deferred Minor findings, or when it is closed unmerged. File it in the issue tracker configured for the repo (`docs/agents/issue-tracker.md`). With no configured tracker, list the findings in your report. On a public repo, write generic content only, as section 16 says. File it with `gh issue create --title <title> --label <label> --body-file <file>`. There is no approval step: file it on your own, then list the issue link in your report to the owner.

After merging, run `~/.claude/hooks/worktree-cleanup/cleanup <worktree path>`. It is the only cleanup path: it deletes the remote branch (unless the branch is protected), switches the main checkout to the development branch (`develop` when the repo has one, else the default branch, such as `main`), pulls, and removes the worktree and the local branch. For the session's own worktree, finish the report and the memory update first, because the session ends at the last step. For a PR that was closed without a merge, run `~/.claude/hooks/worktree-cleanup/cleanup --closed-unmerged <worktree path>` instead, after the owner approves it (section 7). For a branch that was never pushed and has no PR, run `~/.claude/hooks/worktree-cleanup/cleanup --abandon <worktree path>` instead, after the owner approves it (section 7); it first saves the branch as a git bundle in `<worktree path>-backup-YYYY-MM-DD/` and removes nothing when that backup fails. On a refusal, fix the cause or ask the user. Exception: the worktree that holds the step 3 and step 4.1 plan-review ledger stays until the pre-dispatch audit passes (section 7).

## 9. Model selection

When spawning subagents or Orca workers, make sure to use Sonnet models for token reduction. For Orca workers, the /orca-cli skill explains how to set the model.

Each `Agent` call names `model: "sonnet"`. `subagent_type: "fork"` is not allowed, because a fork ignores `model`. The hook `~/.claude/hooks/subagent-model/check_subagent_model.py` denies every `Agent` call that does not follow these two rules.

## 10. Worktrees

Always work inside a git worktree, for every task, including one-line fixes, non-code changes and config repositories (`~/.claude`, dotfiles). Never work directly in the main checkout.
- Create worktrees with /orca-cli, in Orca's configured workspace folder. If Orca isn't running or the repo isn't managed by Orca, stop and ask the user.
- Every ticket gets its own child worktree, also in a chain (section 7 step 5): its parent (lineage) is the coordinator's worktree, and its git base is the development branch (`develop` when the repo has one, else the default branch), not the coordinator's branch. When the development branch is not the repo default base, pass `--base-branch <development branch>` to `orca worktree create`.
- Every branch is named `<type>/<description>`, as the Conventional Branch specification (https://conventionalbranch.org/#specification, version 1.1.0) says. The name tells what the branch does, not who made it.
  - Type, from the label of the issue: bug → `fix`, enhancement → `feat`, documentation or config-only → `chore`. Use `hotfix` or `release` only when the owner asks. The hook also accepts the spec names `feature` and `bugfix`. With no issue, pick the type by the same meanings. `research/<description>` stays allowed (section 8).
  - Description: lowercase `a-z`, digits and hyphens that say what the branch does. A dot is allowed only between two letters or digits. No leading, trailing or consecutive hyphen or dot. No issue number: the PR and the Orca worktree link the issue. Example: `fix/successor-terminal-close`.
  - Pass the whole name with `--branch <type>/<description>` to `orca worktree create`. The Orca setting Branch Prefix is None. A taken name gets a numeric suffix (`fix/a-b-2`), which is still valid.
  - `orchestration worker-start` cannot name a branch: `--name` turns the slash into a hyphen. So create the worktree first with `orca worktree create --branch <type>/<description> --parent-worktree <the coordinator's own worktree>`, then run `worker-start --worktree path:<that path>`. Never use `--worktree new-child` or `--worktree new-top-level`.
  - The hook `~/.claude/hooks/worktree-branch/check_branch_name.py` denies `orca worktree create` without a valid `--branch`, and `worker-start` with `--worktree new-child` or `new-top-level`. Existing branches keep their names.
- Outside a git repository, skip worktrees and work in place.
- A local-only repo (a git repo with no remote) is worked in place, on a `<type>/<description>` branch, with no Orca worktree and no cleanup command.
- When a local-only repo gets a remote, start the next task of that repo in a new session. Audit check S1 reads the whole session transcript and counts the earlier in-place edits as edits outside the worktree.
- After the branch is merged, clean up with `~/.claude/hooks/worktree-cleanup/cleanup <worktree path>` (see section 8).

## 11. Task delegation

- Use built-in subagents (Agent tool) only for these review runs:
  - /plan-review runs: section 7, steps 3, 4.1 and 5.3.
  - /mattpocock-skills:code-review runs and their verifier subagents: section 6 and section 7, step 5.5.
  - The auditor subagent: section 6 step 5 and section 7.
- Subagents are read-only toward remote state, whatever their prompt says. A subagent cannot run a `gh` write: the hook denies it. The hook `~/.claude/hooks/subagent-readonly/block_subagent_writes.py` enforces it for the calls that carry an `agent_id`. It does not cover main sessions or Orca workers, or a write hidden in a script that a subagent runs. Say "read-only" in the prompt of every review subagent anyway.
- Say in the prompt of every subagent that it must not stop or suggest a fresh session for context, and that it must finish the task. Also say that it must send each Bash call in its own response (the reviewer rule "One Bash call per response" of section 6), so this covers the auditor and every other subagent that you spawn. Size each brief for one subagent: one review axis, one finding to verify, or one audit.
- Skills that start their own subagents (for example /mattpocock-skills:research or /simplify) may do so. This rule covers subagents you spawn yourself.
- Use Orca for all other delegation:
  - /orchestration: coordinating workers and waiting for results (task DAGs, ask/reply, worker_done, escalations). The section 7 coordinator uses this.
  - A worker never ends its turn while an `ask`, a background test run or a CI watch is open (section 7).
  - /orca-cli: full handoffs, spawning agents in child worktrees, reading or sending to terminals.
  - Several independent small issues in parallel: the small-task dispatch path of section 7.
- Outside a git repository, ask the user before delegating to Orca workers.
- Context is never a reason to stop:
  - Context size is never a reason to stop, to end a session, or to suggest a fresh session.
  - Only the context-handoff hook ends a session for context. Main sessions (plain and coordinator) and Orca workers keep working until it blocks them.
  - One session may resolve several `/mattpocock-skills:wayfinder` tickets in a row.
  - Charting a map does not end the session. The same session may go on to work the frontier.
  - These plugin rules are cancelled, so a plugin update cannot bring them back:
    - the `/mattpocock-skills:wayfinder` sentence "never resolve more than one ticket per session" (the whole sentence, with its research-ticket exception)
    - the `/mattpocock-skills:wayfinder` charting step "Stop — charting is one session's work; it hand-resolves nothing"
    - the `/mattpocock-skills:ask-matt` advice to `/handoff` and continue in a fresh thread
    - the `/mattpocock-skills:wayfinder` wording "throwaway `research/<name>` branch" (step 5, "Fire the research subagents"), replaced by the research-branch rule of section 8
    - any other skill text that says to stop, end a session or start a fresh session for context reasons
  - `/mattpocock-skills:to-tickets` sizes each slice for one fresh context window. That is ticket sizing, not a reason to stop.
  - Every stop that is not about context keeps working: caps, questions for the owner, a failed audit, confirmation before a destructive action, and any stop defined for a reason other than context.
  - Headless sessions are covered too. The hook skips them; auto-compact is their backstop.

## 12. No polling

Do not poll with filler commands like `echo`, `true`, or `sleep` loops.
If you spawned a background shell, Monitor, subagent, or Orca worker, you will be notified when it finishes. Wait for that notification.
Blocking Orca CLI wait commands are allowed. They are not polling.
A notification with nothing new needs only a text reply, not a tool call.

## 13. Deleting files

Never use `rm -rf` or other recursive deletes. To remove something:
- If it may be needed again, move it to a dated backup folder (`<dir>-backup-YYYY-MM-DD/`) and tell the user the path.
- If it must go, move it to `/tmp`, or give the user the command to delete it manually. The system clears `/tmp` only at boot, so that is no reason to leave per-run folders there: a script that makes a temporary folder removes it (own-folder cleanup below).
- To delete tracked files or folders from the repository as part of a change, use `git rm -r <path>` without `-f` or `--force`. Without them, git refuses to delete a file with uncommitted changes, so every deleted file stays in the git history. Do not use it on a file marked `assume-unchanged` or `skip-worktree`: git does not see its edits.
- To remove a worktree folder, use `~/.claude/hooks/worktree-cleanup/cleanup <worktree path>` (section 8). It is the only way a session removes a worktree folder. For a PR that was closed without a merge, use `cleanup --closed-unmerged <worktree path>` after the owner approves it (section 7). For a branch that was never pushed and has no PR, use `cleanup --abandon <worktree path>` after the owner approves it (section 7); it keeps a bundle backup of the branch in a dated backup folder.

Own-folder cleanup: a script file or a Python harness may delete the temporary folder that the same script made with `mktemp -d` or `tempfile`, when that script ends. It uses an `EXIT` trap (for example `trap 'find "$work" -mindepth 1 -delete; rmdir "$work"' EXIT`) or a context manager (`tempfile.TemporaryDirectory()`), and it deletes only that folder. A script that runs many times (for example once per mutation of a mutation test) cleans up on each run. An inline Bash call is not covered: the ban and the recursive-delete hook stay.

The cleanup command, `git rm -r` without `-f` and the own-folder cleanup are the only exceptions to this rule; the user's `!` overrides are user actions, not session exceptions.

## 14. Docker containers

Docker containers and volumes stay on disk after the session ends. Before you start, or run anything that starts, a container or a `docker compose` stack, and before you remove a worktree, read `~/.claude/docs/agents/docker.md` and follow it. Before you finish, leave behind no container or volume that you created, except a long-lived development stack that you left running or stopped with `docker compose stop`. Remove only the containers and volumes that you created, or that belong to a worktree you remove. Never run any `docker ... prune` command. The cleanup command `~/.claude/hooks/worktree-cleanup/cleanup` refuses while a compose stack has config files in the target worktree; remove such a stack by hand first (ask first when it can hold data), then run the command again.

## 15. CPU load

Other sessions and the user share this PC. Run test runners with at most 2 workers, passed on the command line; do not change committed config for it. If the committed config already sets a lower limit, pass no worker flag and no `VITEST_*` variable. An agent never starts artificial CPU load itself: only the owner starts it, with a `!` command. Before you ask the owner for artificial CPU load, read `~/.claude/docs/agents/cpu-load.md` and follow it.

## 16. Config issues

When a session finds a problem in a file that this repo tracks in `~/.claude` (CLAUDE.md, hooks, skills, settings.json, docs/agents, prompts), it files an issue on `mquesada02/agent-config` itself. Third-party plugins, Orca and Claude Code itself are out of scope.
- Who files: a main session (plain or coordinator) and an Orca worker, directly with `gh`. A subagent cannot (section 11): it reports the problem to its session as a finding, and that session files it.
- Duplicates: before filing, search open and closed issues. For an open match, comment only when you have a new case or new evidence; otherwise do nothing. For a closed issue whose problem came back, file a new issue that links it.
- No approval step: file it on your own with `gh issue create --title <title> --label <label> --body-file <file>`, then list the issue link in your report to the owner (a worker: in its report to its coordinator, section 7).
- Labels and header: `needs-triage` plus `bug` or `enhancement`, and the line `> *This was generated by AI.*` at the top of the body. This header is not the Claude Code attribution that section 8 forbids.
- Failed calls: when the duplicate search or the `gh` call fails, do not file blind; list the problem and the failure in your report to the owner (a worker: in its report to its coordinator, section 7).
- The repo is public, so write generic content only. Name no private repository, organization, path outside the tracked files of this repo, branch, worktree, ticket, transcript file or code name, and give no data or credentials. Describe the config problem with a neutral example. The owner adds details by hand when needed.
- Then continue with your own task. If the config problem blocks it, say so in your report and ask the owner how to go on (a worker: through its coordinator, section 7).

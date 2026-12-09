# Review workflow

Verdictledger stores inputs and results. The reviewer, either a human or an
agent harness, performs the reasoning. The CLI does not call an LLM or infer
findings from prose.

## 1. Resolve the target

Choose exactly one immutable target mode before learning policy or creating a
context:

- `--revision <rev>` for one commit, normally compared with its first parent;
- `--range 'A..B'` for an explicit base and head;
- `--range 'A...B'` for merge-base-to-head semantics;
- `--branch <name> --base <base>` for a branch with an explicit review base;
- `--worktree` for the current `HEAD` plus staged, unstaged, and untracked data.

Do not guess a branch base or substitute the current checkout for pinned
content.

## 2. Learn or select policy

Read repository guidelines, contributor instructions, relevant CI, and test,
lint, and compatibility configuration. Create or select a baseline that
contains evidence-backed rules. For committed targets, pass the resolved target
base as the baseline source revision when tracked policy must reflect
pre-change content. Disclose intentional use of target-head policy.

Do not invent historical evidence. Record known debt separately from defects
introduced by the target.

## 3. Create and inspect the context

Create a context with an explicit goal, a goal file, a Taskledger task, or
`--generic`. `--request` is optional review focus, not a substitute for the goal
contract. Inspect the resulting context and read the exact baseline, goal,
references, patch, status, statistics, commits, and snapshot paths it provides.

The captured net diff is the primary review input. Commit messages and the
current checkout are supporting context only. For a worktree review, inspect
the persisted snapshot.

## 4. Verify the goal, then review independently

For goal-aware work, assess every criterion and accepted-plan requirement with
evidence. Verify Taskledger task-todo claims separately. A `done` claim is not
proof. If no task list applies, say so explicitly.

After goal verification, perform a distinct general code review of the full
net diff. A change can fulfill its goal and still contain unrelated defects.
Report only confirmed findings with a changed-code location, triggering
scenario, impact, and actionable correction. Put uncertain concerns under
questions or residual risk. Apply the pinned baseline's severity policy.

For a generic review, state that no task or goal contract was supplied and
requirement fulfillment was not evaluated. See the skill for the complete
handout outline.

## 5. Persist results and corrections

Create a reviewer-authored Markdown handout with `review create`. The verdict
is stored in record metadata; use `## Decision` in the body rather than a
competing generated verdict section. Assessment JSON, when supplied, is stored
as a versioned sidecar.

Corrections are append-only. Use `review revise` to add a version to an
existing thread and preserve its pinned baseline and goal by default. A
re-review normally covers the complete final net diff against the intended
original base. Override pinned policy only when explicitly requested and
explain the override.

For multiple independent reviewers, use one context and a separate review
thread per run. Do not expose earlier runs to later reviewers. Export handouts
after the runs finish when root-level delivery would compromise blindness.
See {doc}`comparisons` for the comparison process.

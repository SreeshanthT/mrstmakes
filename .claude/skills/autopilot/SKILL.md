---
name: autopilot
description: Work through every open issue of a Mr. ST Makes phase without stopping - plan, self-approve, implement, PR to dev, self-review, merge into dev, next issue. Use only when the user runs /autopilot or asks to complete a phase autonomously.
argument-hint: "[phase number, default 1]"
---

Complete phase `$ARGUMENTS` (default 1) issue by issue. The user has authorised this loop to approve its own plans and to merge PRs **into `dev` only**. `main` is never touched: no push, no merge, no PR merge with base `main`. The user merges `dev` → `main`.

Keep a running log in the scratchpad (`autopilot-phase<N>.md`): issue, PR, result or skip reason.

## 0. Setup
- `git fetch origin && git switch dev && git pull --ff-only`. If `dev` does not exist, stop and tell the user.
- Working tree must be clean; if not, stop and report.

## 1. Pick the issue
1. **Resume first:** any phase-`<N>` issue labelled `status:in-progress`, `status:approved` or `status:in-review` (with an open PR to `dev`) is continued from its current step before anything new.
2. Otherwise apply the `/next` selection rules across the phase's milestones in title order (`P<N>.1` first): lowest-numbered open issue with no `status:*` label, no `blocked` label, and every "Depends on" issue closed.
3. **Human-only check:** if the issue needs real-world action an agent cannot do (test shipments, signing up for accounts, buying hosting, business decisions), comment why, add label `blocked`, log it, and pick again.
4. If nothing is left, go to step 8.

## 2. Plan and self-approve
- Run the `/plan-issue` steps (read issue, docs, code; post the plan comment).
- If something essential is unclear or a doc decision is open: comment the question, add `blocked`, remove `status:*`, log, back to step 1.
- Otherwise: `gh issue edit <n> --remove-label status:planned --add-label status:approved` and comment "Self-approved by autopilot."

## 3. Implement
- Run the `/implement` steps: branch `issue-<n>-<slug>` from `dev`, code, tests, docs, `./scripts/ci.sh`, push, `gh pr create --base dev`.
- CI still red after 3 honest fix attempts → comment what fails, add `blocked`, leave the PR open, log, `git switch dev`, back to step 1. Never skip, delete or weaken tests to get green.

## 4. Self-review
- Run the `/self-review` steps: `reviewer` agent, fix real findings, CI green, summary comment, label `status:in-review`.

## 5. Merge gate
- `gh pr checks <pr> --watch`. Red → fix and push (max 2 tries), otherwise skip as in step 3.
- Confirm `gh pr view <pr> --json baseRefName` is `dev`. Then `gh pr merge <pr> --squash --delete-branch`.

## 6. Close the issue
Merging into `dev` does not trigger `Closes #n` (only the default branch does), so:
- `gh issue close <n> --comment "Merged into dev in #<pr>."`
- remove the `status:in-review` label.

## 7. Next
`git switch dev && git pull --ff-only`, append to the log, back to step 1.

## 8. Finish
Report to the user:
- merged: issue → PR table;
- skipped / blocked: issue → reason;
- next step: the user opens and merges a `dev` → `main` PR.

## Rules for the whole run
- Never push to, merge into or open-and-merge anything with base `main`. Never force-push, never `git reset --hard`.
- One issue at a time; always branch from a freshly pulled `dev`.
- CLAUDE.md engineering rules apply to every issue.
- If the same problem keeps blocking several issues (e.g. CI infra broken), stop the run and report instead of skipping everything.

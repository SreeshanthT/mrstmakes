---
name: plan-milestones
description: Break a roadmap phase of Mr. ST Makes into GitHub milestones and issues. Drafts first, creates on GitHub only after the user approves. Use when the user asks to plan a phase, create milestones, or break work into issues.
argument-hint: "[phase number, default 1]"
---

Plan phase `$ARGUMENTS` (default 1) as milestones and issues.

## 1. Gather context
- Read `docs/01-system-architecture-plan.md` (roadmap, open decisions), `docs/04`–`docs/06`, `backend/README.md` ("Not built yet"), and skim the existing apps to see what already exists.
- Check what is already on GitHub so you do not duplicate it:
  `gh api repos/SreeshanthT/mrstmakes/milestones?state=all` and `gh issue list --state all --limit 200 --json number,title,milestone,labels`.

## 2. Draft
Write the draft to `.claude/plans/milestones-phase<N>.md` (git-ignored) and show it to the user. Rules:
- Each milestone is a usable slice, roughly 1–2 weeks of work, in dependency order. Title: `P<N>.<k> <Name>` (e.g. `P1.1 Orders & customers`). One-line description of the outcome.
- Each issue is one PR's worth of work (about half a day to two days). Use this body (matches `.github/ISSUE_TEMPLATE/task.md`):

  ```
  **Phase:** N
  **Milestone:** P<N>.<k> <Name>

  **What needs to be done**
  ...
  **Files likely touched**
  ...
  **Tests**
  ...
  **Done when**
  - [ ] ...
  ```
- Labels per issue: `task`, `phase:<N>`, one `area:*`.
- Mark dependencies ("Depends on: <issue title>") and note any open decision from the docs that blocks an issue.
- End the draft with a table: milestone → issue count.

**Stop here and ask the user to approve or change the draft.** Do not create anything on GitHub before an explicit OK.

## 3. Create on GitHub (after approval)
1. Labels (skip existing, `gh label create ... --force` is fine for updating colour/description):
   `phase:1`..`phase:4`, `area:core|catalog|production|inventory|sales|fulfilment|website|docs`,
   `status:planned`, `status:approved`, `status:in-progress`, `status:in-review`.
2. Milestones: `gh api repos/SreeshanthT/mrstmakes/milestones -f title="..." -f description="..."` (skip titles that already exist).
3. Issues in draft order: `gh issue create --title ... --body-file <tmp> --milestone "<title>" --label task --label phase:N --label area:x`. Write each body to a temp file in the scratchpad; skip titles that already exist. After creating, replace "Depends on: <title>" with "Depends on: #<n>" via `gh issue edit`.
4. Report a table: milestone → issue numbers, with links. Suggest `/next` as the next step.

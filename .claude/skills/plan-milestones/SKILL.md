---
name: plan-milestones
description: Break a roadmap phase of Mr. ST Makes into GitHub milestones and issues. Drafts first, creates on GitHub only after the user approves. Use when the user asks to plan a phase, create milestones, or break work into issues.
argument-hint: "[phase number, default 1]"
---

Plan phase `$ARGUMENTS` (default 1) as milestones and issues.

## 1. Draft with the `phase-planner` agent
- Launch the `phase-planner` agent (Agent tool, `subagent_type: phase-planner`) with the phase number and any notes or constraints the user gave. It researches the docs, the code and the existing GitHub items in its own context, and returns the draft in a fixed format.
- Save its output unchanged to `.claude/plans/milestones-phase<N>.md` (git-ignored).
- Show the user the **Summary** table, the **Blocked by open decisions** list and the **Assumptions**, and give the path of the full draft file.

## 2. Review with the user
**Stop here and ask the user to approve or change the draft.** Do not create anything on GitHub before an explicit OK.
- Small changes (rename, move, drop or merge issues): edit the draft file yourself and show what changed.
- Large rework ("split P1.2", "toys later", "website first"): run `phase-planner` again with the user's notes added, and save the new draft over the old one.

## 3. Create on GitHub (after approval)
1. Labels (skip existing, `gh label create ... --force` is fine for updating colour/description):
   `phase:1`..`phase:4`, `area:core|catalog|production|inventory|sales|fulfilment|website|docs`,
   `status:planned`, `status:approved`, `status:in-progress`, `status:in-review`.
2. Milestones: `gh api repos/SreeshanthT/mrstmakes/milestones -f title="..." -f description="..."` (skip titles that already exist).
3. Issues in draft order (title, labels and body taken from the draft; the `Labels:` and `Depends on:` lines are not part of the body, put "Depends on" at the top of the body): `gh issue create --title ... --body-file <tmp> --milestone "<title>" --label task --label phase:N --label area:x`. Write each body to a temp file in the scratchpad; skip titles that already exist. After creating, replace "Depends on: <title>" with "Depends on: #<n>" via `gh issue edit`.
4. Report a table: milestone → issue numbers, with links. Suggest `/next` as the next step.

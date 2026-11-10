---
name: status
description: Show Mr. ST Makes project progress from GitHub - milestones, issue states and PRs waiting for review. Use when the user asks for status or progress.
---

1. `gh api "repos/SreeshanthT/mrstmakes/milestones?state=all&sort=title"` → for each: title, open/closed issue counts, % done.
2. `gh issue list --state open --limit 200 --json number,title,milestone,labels` → group by `status:*` label.
3. `gh pr list --state open --json number,title,headRefName,statusCheckRollup,labels`.

Report briefly:

- Milestone table: milestone | done/total | %.
- **Waiting for you:** plans to approve (`status:planned`), PRs to review (`status:in-review`).
- **In progress:** `status:in-progress` / `status:approved`.
- **Next up:** the issue `/next` would pick.

If there are no milestones yet, say so and suggest `/plan-milestones 1`.

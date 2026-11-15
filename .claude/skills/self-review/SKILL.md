---
name: self-review
description: Self-review a Mr. ST Makes pull request with the independent reviewer agent, fix real findings, push, and post a summary comment. Use after implementing an issue or when the user asks for a self-review.
argument-hint: "[PR number, default: PR of current branch]"
---

1. Find the PR: `$ARGUMENTS`, or `gh pr view --json number,headRefName,body` for the current branch. Make sure the current branch is the PR branch and the tree is clean.
2. Launch the `reviewer` agent (Agent tool, `subagent_type: reviewer`) with: the PR number, the linked issue number, and "review this PR against CLAUDE.md and the approved plan on the issue". Do not pass your own opinion of the code; the point is a fresh look.
3. For each finding, check it yourself against the code:
   - real → fix it, add or adjust a test if it is a behaviour bug;
   - not real or out of scope → note why (out-of-scope items can become a new issue, ask the user first).
4. If anything changed: run `./scripts/ci.sh` until green, commit `<area>: address self-review (#<issue>)`, push.
5. Post one PR comment (`gh pr comment <n> --body-file <tmp>`):

   ```
   ## Self-review
   Reviewer agent found N items.

   | # | Finding | Severity | Action |
   |---|---|---|---|
   | 1 | ... | high | fixed in <sha> |
   | 2 | ... | low | not changed: <reason> |

   CI: green. Ready for review.
   ```
6. Labels on the issue (and PR): remove `status:in-progress`, add `status:in-review`.
7. Tell the user the PR is ready for their review, with the link. Never merge here; `/autopilot` does the merge into `dev`.

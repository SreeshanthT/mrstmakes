---
name: next
description: Pick the next GitHub issue to work on in Mr. ST Makes (earliest open milestone, not already in progress) and start planning it. Use when the user says "next", "what's next", or "start the next issue".
argument-hint: "[milestone title, optional]"
---

1. Find the target milestone: `$ARGUMENTS` if given, else the open milestone with the lowest `P<N>.<k>` title:
   `gh api "repos/SreeshanthT/mrstmakes/milestones?state=open&sort=title"`.
2. List its open issues: `gh issue list --milestone "<title>" --state open --json number,title,labels,body`.
3. First check for unfinished work and mention it:
   - issues labelled `status:in-review` → waiting for the user's review/merge;
   - `status:in-progress` → resume with `/implement <n>`;
   - `status:approved` → ready to implement, offer `/implement <n>`;
   - `status:planned` → waiting for the user's plan approval.
4. Otherwise choose the lowest-numbered issue with no `status:*` label and no `blocked` label, whose "Depends on" issues are all closed. (A `blocked` issue waits on an open decision; mention it only if nothing else is left.) If several look equally good, show the top 3 and ask.
5. Run the `/plan-issue` steps for the chosen issue.

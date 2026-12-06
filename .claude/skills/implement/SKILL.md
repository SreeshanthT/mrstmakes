---
name: implement
description: Implement an approved GitHub issue of Mr. ST Makes on its own branch, run CI, open a PR, then self-review. Use only after the issue's plan has been approved.
argument-hint: "<issue number>"
---

Implement issue #$ARGUMENTS.

## 0. Gate
- `gh issue view $ARGUMENTS --comments --json title,labels,milestone,comments,body`.
- Proceed only if the issue has label `status:approved`, or the user approved the plan in this conversation (then add `status:approved` yourself). If there is no plan comment, run `/plan-issue $ARGUMENTS` instead and stop.
- If a branch `issue-$ARGUMENTS-*` already exists (local or remote), switch to it and continue from where it stopped.

## 1. Branch
```
git fetch origin
git switch dev && git pull --ff-only
git switch -c issue-$ARGUMENTS-<short-slug>
gh issue edit $ARGUMENTS --remove-label status:approved --add-label status:in-progress
```

## 2. Build
- Follow the approved plan. If the plan turns out wrong, stop, comment on the issue with what changed and why, and ask.
- Follow `CLAUDE.md` rules (services hold rules, stock via inventory services, role checks, error shape, migrations, docs).
- Add tests for every "Done when" item.
- Commit in small logical steps: `<area>: <summary> (#$ARGUMENTS)`.

## 3. Verify
- Run `./scripts/ci.sh` (Bash) until it is green. Fix failures; do not skip or weaken tests.
- Tick through the issue's "Done when" list and confirm each one.

## 4. Pull request
```
git push -u origin issue-$ARGUMENTS-<short-slug>
gh pr create --base dev --title "<issue title> (#$ARGUMENTS)" --body-file <tmp> --milestone "<issue milestone>" --label <same area/phase labels>
```
PR body = `.github/pull_request_template.md` filled in (What and why, checklist ticked honestly) + `Closes #$ARGUMENTS`.

## 5. Self-review
Run the `/self-review` steps on the new PR. Then report to the user: PR link, what was built, CI status, self-review result. Do not merge here; only `/autopilot` merges, and only into `dev`.

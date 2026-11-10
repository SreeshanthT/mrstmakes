# Mr. ST Makes: notes for Claude

A 3D-printing business from Kerala. This repo holds the brand, the website, the planning docs and the **Ops core** (Django + DRF in `backend/`) that tracks production, stock, orders and shipments. Start with [README.md](README.md) and [docs/README.md](docs/README.md); do not copy their content here.

| Folder | Purpose |
|---|---|
| `docs/` | Architecture, tech stack, roles, user flows, database design, API design (the source of truth for what to build) |
| `backend/` | Django apps: `core`, `catalog`, `production`, `inventory`, `sales`, `fulfilment` |
| `website/` | Static landing page and category explorer |
| `branding/` | Logos, colours, brand guide |
| `scripts/ci.sh` | The only CI entry point (check, migrations check, tests) |

## Engineering rules

- Business rules live in each app's `services.py`; views and serializers stay thin.
- Stock changes **only** through `backend/apps/inventory/services.py`.
- Every endpoint has a role check (deny by default) and uses the shared error shape in `apps/core/exceptions.py`.
- Model changes come with a committed migration; `makemigrations --check` must pass.
- New behaviour comes with tests (services and HTTP, see `apps/production/tests/` for the pattern).
- If a table, endpoint or rule changes, update the matching file in `docs/` in the same PR.
- Run `./scripts/ci.sh` and get it green before every push.

## Workflow (step-driven development)

Work is tracked on GitHub: **milestones** group **issues**; one issue = one branch = one PR.

1. `/plan-milestones <phase>`: the `phase-planner` agent drafts milestones and issues from the docs and code; Claude shows the draft, show them, create them on GitHub **only after the user approves**.
2. `/next`: pick the next open issue in the earliest open milestone.
3. `/plan-issue <n>`: post an implementation plan as a comment on the issue, label `status:planned`, then **stop and wait**.
4. `/implement <n>`: only after approval (label `status:approved` or the user says so). Branch, code, tests, CI, push, open PR.
5. `/self-review [pr]`: the `reviewer` agent reviews the PR diff; fix real findings, push, post a summary comment, label `status:in-review`.
6. The user reviews and merges. `/status` shows progress at any time.

Hard rules:

- **Never** commit to, push to or merge into `main`. Never run `gh pr merge`. The user merges.
- Never write code for an issue whose plan is not approved.
- Branch name: `issue-<n>-<short-slug>` from an up-to-date `main`.
- Commit message: `<area>: <summary> (#<n>)`, e.g. `sales: add order create service (#12)`.
- PR body: the filled `.github/pull_request_template.md` plus `Closes #<n>`; set the issue's milestone on the PR.
- Status labels move forward only: `status:planned` → `status:approved` → `status:in-progress` → `status:in-review`. Remove the previous one when adding the next.
- If something in the issue is unclear or the plan turns out wrong while coding, stop and comment on the issue instead of guessing.

Labels: `phase:1`..`phase:4`, `area:core|catalog|production|inventory|sales|fulfilment|website|docs`, `status:*` above, plus `task` / `bug`.

The user writes in Malayalam or English; reply in the same language. Keep code, commits, issues and PRs in English.

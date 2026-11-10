---
name: plan-issue
description: Write an implementation plan for one GitHub issue of Mr. ST Makes and post it as an issue comment for the user's approval. No code is written. Use when the user asks to plan an issue.
argument-hint: "<issue number>"
---

Plan issue #$ARGUMENTS. Do not write or change any code in this step.

1. Read the issue: `gh issue view $ARGUMENTS --comments`. Check that every "Depends on" issue is closed; if not, say so and stop.
2. Read the docs the issue relates to (`docs/05-database-design.md`, `docs/06-api-design.md`, flows in `docs/04-user-flows.md`) and the existing code it touches. Look for services, helpers, factories and test patterns to reuse.
3. If something essential is unclear or a doc decision is open, ask the user before posting.
4. Post the plan as a comment (`gh issue comment $ARGUMENTS --body-file <tmp>`), format:

   ```
   ## Implementation plan

   **Approach**
   2–5 sentences.

   **Changes**
   - `path/file.py`: what changes
   - ...

   **Reuses**
   - existing functions/helpers

   **Tests**
   - what each new test proves

   **Docs**
   - docs files to update, or "none"

   **Risks / questions**
   - ...

   Reply "approved" (or add label `status:approved`) to start.
   ```
5. Label: `gh issue edit $ARGUMENTS --add-label status:planned`.
6. Tell the user the plan is posted (link) with a 3-line summary, and **stop**. Implementation starts only with `/implement $ARGUMENTS` after approval.

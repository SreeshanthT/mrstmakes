#!/usr/bin/env bash
# PreToolUse guard: Claude never commits to, pushes to or merges into main.
# Claude may merge PRs whose base is dev (used by /autopilot). Everything into main is the user's.
# Reads the tool call JSON on stdin. Exit 2 blocks the call and shows stderr to Claude.
input="$(cat)"
# Match only where a command starts (start of the command string, or after ; & | ( or a newline),
# so the words inside a PR body, commit message or file content do not trigger the guard.
start='("command": *"|;|&|\||\(|\\n) *'

if printf '%s' "$input" | grep -Eq "${start}gh +pr +merge"; then
  # PR number given right after "merge", else the PR of the current branch.
  pr="$(printf '%s' "$input" | grep -Eo "gh +pr +merge +[0-9]+" | head -1 | grep -Eo '[0-9]+$')"
  base="$(cd "${CLAUDE_PROJECT_DIR:-.}" && gh pr view $pr --json baseRefName --jq .baseRefName 2>/dev/null)"
  if [ "$base" != "dev" ]; then
    echo "Blocked: Claude only merges PRs into dev (this PR's base is '${base:-unknown}'). The user merges into main." >&2
    exit 2
  fi
fi

if printf '%s' "$input" | grep -Eq "${start}git +(-C +[^ ]+ +)?(push|merge)[^\"\\]*[ :/]main( |\"|\\\\|$)"; then
  echo "Blocked: Claude never pushes or merges into main." >&2
  exit 2
fi

if printf '%s' "$input" | grep -Eq "${start}git +(-C +[^ ]+ +)?(commit|push|merge|rebase)"; then
  branch="$(git -C "${CLAUDE_PROJECT_DIR:-.}" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  if [ "$branch" = "main" ] || [ "$branch" = "master" ]; then
    echo "Blocked: you are on '$branch'. Switch to dev or an issue branch first." >&2
    exit 2
  fi
fi

exit 0

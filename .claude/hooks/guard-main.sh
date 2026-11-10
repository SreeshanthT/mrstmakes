#!/usr/bin/env bash
# PreToolUse guard: Claude never commits to, pushes to or merges into main.
# Reads the tool call JSON on stdin. Exit 2 blocks the call and shows stderr to Claude.
input="$(cat)"
# Match only where a command starts (start of the command string, or after ; & | ( or a newline),
# so the words inside a PR body or commit message do not trigger the guard.
start='("command": *"|;|&|\||\(|\\n) *'

if printf '%s' "$input" | grep -Eq "${start}gh +pr +merge"; then
  echo "Blocked: Claude does not merge PRs. The user reviews and merges." >&2
  exit 2
fi

if printf '%s' "$input" | grep -Eq "${start}git +(-C +[^ ]+ +)?(commit|push|merge|rebase)"; then
  branch="$(git -C "${CLAUDE_PROJECT_DIR:-.}" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  if [ "$branch" = "main" ] || [ "$branch" = "master" ]; then
    echo "Blocked: you are on '$branch'. Create an issue branch first (git switch -c issue-<n>-<slug>)." >&2
    exit 2
  fi
fi

exit 0

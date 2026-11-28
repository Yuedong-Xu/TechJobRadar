#!/bin/sh
# Claude Code PostToolUse hook: after Claude edits or writes a Python file,
# run ruff on that file. Exit code 2 sends ruff's report back to Claude,
# so problems get fixed right away instead of failing later in CI.
#
# Claude Code passes details of the tool call as JSON on stdin.

file="$(jq -r '.tool_input.file_path // empty')"

# Only check Python files that exist.
case "$file" in
  *.py) ;;
  *) exit 0 ;;
esac
[ -f "$file" ] || exit 0

# Use the project's conda env even if another env is active in the terminal
# that started Claude Code. Calling the env's Python directly is fast;
# `conda run` is the slower fallback.
env_python="$(dirname "${CONDA_EXE:-/nonexistent/conda}")/../envs/techjobradar/bin/python"
if [ -x "$env_python" ]; then
  run_ruff() { "$env_python" -m ruff "$@"; }
else
  run_ruff() { "${CONDA_EXE:-conda}" run -n techjobradar python -m ruff "$@"; }
fi

status=0
check_output="$(run_ruff check "$file" 2>&1)" || status=1
format_output="$(run_ruff format --diff "$file" 2>&1)" || status=1

if [ "$status" -ne 0 ]; then
  {
    echo "ruff found problems in $file:"
    echo "$check_output"
    echo "$format_output"
  } >&2
  exit 2
fi
exit 0

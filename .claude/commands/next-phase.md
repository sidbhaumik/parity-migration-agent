Read docs/BUILD_PLAN.md and find the first phase whose status is not "done".
Restate that phase's goal and "done when" criteria, then propose a plan in 3–6 bullets
listing the files you will create or change. Wait for my approval before writing code.
When finished: run `uv run pytest -q` and `uv run ruff check .`, fix any failures,
update the Status table in docs/BUILD_PLAN.md, and suggest a commit message.

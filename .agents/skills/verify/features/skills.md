# Project skills

The TUI includes workspace skills in its slash completion menu and submits the completed skill name with user arguments.

## Sub-features

- Discover a workspace skill and complete its name.
- Apply the skill instructions to a submitted message.

## How to get to it (user POV)

Create a skill under `.bt/skills/` in the Core workspace. Open the TUI, type the beginning of its slash command, and press Enter to complete the highlighted item. Add arguments and press Enter to submit.

## Driving it with Textual Pilot

- Run `uv run --no-sync python .agents/skills/verify/scripts/smoke.py skills`. It seeds `.bt/skills/verify-project.md`, types `/verify-proj`, and captures the completion menu. Enter must put `/verify-project` in the input.
- To verify activation with arguments, run `uv run --no-sync pytest tests/integration/test_project_memory_tui.py::test_daemon_tui_skills_budget_and_memory_without_model_api -v`. This test submits `/project-check verify` and requires `Check task: verify` in the request received by the local provider stub.

## Gotchas

- Enter selects the completion while the menu is open. Submission happens after you supply the rest of the input.
- Completion proves discovery. Activation evidence comes from a submitted message and its provider request.

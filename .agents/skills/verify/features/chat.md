# Chat and context

The user sends messages from the TUI, sees responses and run status in the log, and can compact a conversation.

## Sub-features

- Submit a prompt and observe the reply and completion.
- See a context budget error for an oversized request.
- Request compaction with `/compact`.

## How to get to it (user POV)

Wait for `ready` in the TUI, type a message, and press Enter. Submit `/compact` in the same session after it has conversation history.

## Driving it with Textual Pilot

- Run `uv run --no-sync pytest tests/unit/test_tui_app.py tests/integration/test_project_memory_tui.py::test_daemon_tui_skills_budget_and_memory_without_model_api -v` for prompt and event rendering and the TUI's `Context budget exceeded` path.
- For end-to-end chat, use the isolated terminal setup in the skill with a configured model. Submit `Reply with the single word Quartz`. Capture the submitted prompt, streamed reply, terminal run status, and matching user and assistant rows in the isolated session's `thread.jsonl`.
- To prove compaction, first build conversation history long enough to compact. Submit `/compact` and capture the TUI result plus the changed `thread.jsonl` and its backup.

## Gotchas

- An offline startup and context budget check can run without credentials. A live reply and model-backed compaction require a provider.
- The TUI component tests inject events and cover rendering. For changes to streaming or persistence, also drive a submitted message through Core.

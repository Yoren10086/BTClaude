---
name: verify
description: Verify BTClaude through its Textual terminal UI and local Core daemon. Use after changes to the TUI, session IPC, project memory, skills, chat, or tool approvals.
---

# Verify BTClaude

Start with the TUI for user-facing changes. Use `bt ping` for daemon diagnosis and the relevant feature recipe for behavioral evidence. [Feature map](features/README.md)

## Launch

From the repository root, install the Python 3.12 development environment with `uv sync` if needed. Run the automated memory journey.

```text
uv run --no-sync python .agents/skills/verify/scripts/smoke.py memory
```

If the checkout already has a Python 3.12 virtual environment with BTClaude installed in editable mode, you can use that environment's interpreter to run the script. An immediate import failure means the interpreter or dependencies need attention.

The script uses a fresh workspace, fake home, explicit TOML config, and a free loopback port. Core initializes its own SQLite and session directories. The isolated run omits `ANTHROPIC_*` and inherited `BT_*` variables, and reads its config from the scratch directory. Run scripts in parallel only through separate invocations, each with its own port and files.

## Doctor

Run `smoke.py connection` with the same interpreter. The script waits for its own Core listener, then runs a read-only ping against it and checks the returned version. The TUI must display `ready` with an enabled `#prompt`. The connection journey also checks that the created session closes when the user presses Ctrl+Q.

If startup fails, read `core.log` and `transcript.txt` under the printed evidence path. If another process grabs the selected port before Core binds it, rerun for a fresh port.

## Drive

- Use `smoke.py connection` for connection and session lifecycle, `smoke.py memory` for project memory, and `smoke.py skills` for project skill completion.
- For layout changes, run `smoke.py layout` to check wide and narrow layouts and capture SVGs. Run `smoke.py terminal` in the actual terminal to check font rendering and shortcut delivery. [TUI layout checks](features/layout.md)
- For other paths, use the recipe in the feature map. Textual Pilot can drive `BtTuiApp.run_test()` using `#prompt`, `#header`, and `#log-view`. Submit with `pilot.press("enter")` and wait for new output related to the current action.

## Evidence

The helper prints a unique directory under `runs/verification/`. Keep `transcript.txt`, `core.log`, and the SVG screenshots from that run. The transcript records the commands, observed TUI output, and checks of the session metadata and memory database.

For additional journeys, record the input, the resulting UI state, and any file or database effect. A provider stub can prove app behavior at the model boundary. Report live model, real terminal, and replay coverage only for journeys that exercise them.

## Cleanup

In `terminal` mode, press Ctrl+Q in the TUI. The helper checks that the session closed. Every mode reaps its own Core child and removes its scratch directory on success or failure. The evidence directory survives cleanup.

## Helpers

Run `uv run --no-sync python .agents/skills/verify/scripts/smoke.py --help` to list the available journeys. [Python helper](scripts/smoke.py)

# Project memory

Project memory stores facts for the current Core workspace and lets the user find or forget them without calling a model.

## Sub-features

- Remember and list a fact.
- Search for matching and absent terms.
- Forget a fact and confirm deletion.

## How to get to it (user POV)

At the TUI prompt, submit `/memory remember Quartz verification marker`, `/memory list`, `/memory search Quartz`, or `/memory forget 1`. Use the ID shown by `remember` when working with an existing store.

## Driving it with Textual Pilot

Run `uv run --no-sync python .agents/skills/verify/scripts/smoke.py memory`. It starts with an empty database and tests those commands, a missing search term, and the empty list after deletion. Read the new lines from `#log-view` and confirm the SQLite row appears after saving and disappears after forgetting.

## Gotchas

- Core chooses the project scope from its working directory.
- The ID is `1` in the helper's fresh database. Reusing state changes the ID and invalidates that precondition.

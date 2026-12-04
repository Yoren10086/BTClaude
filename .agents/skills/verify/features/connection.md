# Connection and session

BTClaude connects the terminal UI to Core and creates a chat session when it becomes ready.

## Sub-features

- Ping the daemon and check its version.
- Open a chat session, then close it with Ctrl+Q.
- Observe reconnect and replay when the change affects either path.

## How to get to it (user POV)

Start `bt-core` and open `bt-tui` with the same host and port. Press Ctrl+Q to close the session. Use `bt ping` for connection diagnosis. To replay earlier events, open `bt-tui --replay RUN_ID` with a run ID from the same isolated workspace or home.

## Driving it with Textual Pilot

Run `uv run --no-sync python .agents/skills/verify/scripts/smoke.py connection`. Require a successful ping, a `ready` header, an enabled input box, and session metadata that changes from `active` to `closed` after Ctrl+Q.

For reconnect changes, start the TUI before its isolated Core and capture `disconnected, retrying...` followed by `ready` when Core starts. For replay, capture an event from the selected run in the visible log. For IPC-only replay coverage, see the existing integration case. [Replay test](../../../../tests/integration/test_s2_dual_process.py)

## Gotchas

- A successful ping proves reachability and version. TUI readiness also requires IPC subscription and session creation.
- Replay requires recorded events from a run in the same workspace or home. An empty session supplies no replay evidence.

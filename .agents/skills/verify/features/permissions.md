# Tool approvals

When a tool requires approval, the TUI displays the pending request and lets the user allow or deny it.

## Sub-features

- Allow or deny one invocation and observe its result.
- Persist an approval decision and observe a repeated invocation.

## How to get to it (user POV)

Submit a prompt that asks the agent to use a tool requiring approval. When the selector appears, press `y` for Allow once, `n` for Deny, `a` for Always allow, or `d` for Always deny.

## Driving it with Textual Pilot

- Run `uv run --no-sync pytest tests/integration/test_s5_permission_flow.py -v` for runner-level allow, deny, and repeated-allow checks. The existing test uses a local provider stub and a benign `echo` command.
- For TUI keyboard behavior, use an isolated Core and request a harmless tool action, such as writing `Quartz` to a new file inside the scratch workspace. Wait for `PermissionSelect` and capture the prompt. Press `y` with Pilot or in the terminal, then inspect the tool result and the file.
- Repeat with a different scratch file and press `n`. Capture the denial and verify that the second file is absent. To prove a persistent decision, inspect the isolated `policy.toml` and repeat the same tool call in a fresh session.

## Gotchas

- Runner tests do not press TUI keys. A keyboard change requires a mounted TUI and visible permission selector.
- Existing policy can bypass the prompt. Start with a fresh home when proving the first request.

# BTClaude verification map

Run each journey in its own disposable workspace. See the launch and cleanup commands in the skill. [Verification skill](../SKILL.md)

| Feature | Automated coverage |
| --- | --- |
| [Connection and session](connection.md) | Core ping, TUI readiness, and session close |
| [Project memory](memory.md) | Remember, list, search, forget, and SQLite persistence |
| [Project skills](skills.md) | Project skill discovery and completion, plus an integration test for activation |
| [TUI layout](layout.md) | Bounds and overlap checks at two sizes, with SVGs for mixed text and slash completion |
| [Chat and context](chat.md) | TUI rendering and context budget checks with existing tests |
| [Tool approvals](permissions.md) | Existing approval decision tests at the runner boundary |

For each run, record the feature path, command, exit code, action, visible result, and any persisted effect. If a precondition is unavailable, record what was attempted and which outcome remains unverified.

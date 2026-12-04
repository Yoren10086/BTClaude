# TUI layout

The header, log, completion menu, and prompt should remain visible and in order when the user resizes the terminal. Mixed Chinese and English output should stay readable.

## Sub-features

- Resize the terminal with a populated log and open slash completion.
- Check mixed-width text wrapping and keyboard delivery in the user's terminal.

## How to get to it (user POV)

Open BTClaude, wait for `ready`, and list a memory that contains Chinese and English text. Resize the terminal and type `/mem` to show completion above the prompt.

## Driving it with Textual Pilot

Run from the repository root.

```text
uv run --no-sync python .agents/skills/verify/scripts/smoke.py layout
```

The helper saves and lists a mixed-language test memory, then opens slash completion at 105×32 and 60×22 cells. It checks that the header, log, menu, and input box fit inside the viewport and do not overlap. Inspect the `text-*.svg` and `completion-*.svg` captures for wrapping, clipping, and readability. The transcript records each region.

For actual terminal rendering, run the following in the terminal you want to check. The helper launches the real TUI in that terminal against an isolated Core.

```text
uv run --no-sync python .agents/skills/verify/scripts/smoke.py terminal
```

1. At `ready`, submit `/memory remember Quartz 中文 English 0123456789 混排布局检查。重复字段用于检查窄窗口换行与日志可读性。`.
2. Submit `/memory list`. Observe the log and prompt at a wider size, then narrow the window to about 60 columns. Confirm that the text wraps without covering the prompt and the input remains usable.
3. Type `/mem` and inspect the completion menu above the prompt. Press Escape, then Ctrl+Q. Check the transcript for `Session after quit: closed`.
4. Record the terminal, font, approximate dimensions, and result. Save screenshots in the evidence directory printed before startup.

## Gotchas

- The automatic check measures Textual's layout. Real terminal glyph width, font, and intercepted shortcuts require the interactive run.
- On Windows, perform the terminal steps directly. The Computer Use plugin excludes Windows terminal apps from UI automation.
- The terminal helper requires interactive input and output. Run it in a terminal window.

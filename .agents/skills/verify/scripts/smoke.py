#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from time import monotonic, sleep
from typing import TextIO

from textual.pilot import Pilot
from textual.widgets import Label, Static

import bt_claude
from bt_claude.tui.app import BtTuiApp, ChatTextArea, SlashCompleteWidget

ROOT = Path(__file__).resolve().parents[4]
HOST = "127.0.0.1"
FACT = "Quartz verification marker"
LAYOUT_FACT = (
    "Quartz 中文 English 0123456789 混排布局检查。"
    "重复字段用于检查窄窗口换行与日志可读性。"
)
LAYOUT_SIZES = ((105, 32), (60, 22))


# 等待可观测的 TUI 状态，超时时报告没有出现的结果
async def wait_for[T](pilot: Pilot[None], observe: Callable[[], T], expected: str) -> T:
    try:
        async with asyncio.timeout(5):
            while True:
                value = observe()
                if value:
                    return value
                await pilot.pause(0.02)
    except TimeoutError as exc:
        raise RuntimeError(f"TUI did not show {expected}") from exc


# 等待已启动的 Core 记录监听地址，再通过正式 CLI 检查版本和响应
def doctor(
    core: subprocess.Popen[bytes], workspace: Path, env: dict[str, str],
    port: int, log: Path, evidence: TextIO,
) -> None:
    ready = f"listening addr={HOST}:{port}"
    deadline = monotonic() + 10
    while ready not in log.read_text(encoding="utf-8", errors="replace"):
        if core.poll() is not None or monotonic() >= deadline:
            raise RuntimeError(f"Core did not report {ready}; inspect {log}")
        sleep(0.05)
    command = [sys.executable, "-m", "bt_claude.cli", "ping"]
    result = subprocess.run(
        command, cwd=workspace, env=env, capture_output=True, text=True, timeout=12,
    )
    expected = f"pong server={bt_claude.__version__} "
    print(f"$ {subprocess.list2cmdline(command)}", file=evidence)
    print(f"exit={result.returncode}\n{result.stdout}{result.stderr}", file=evidence, flush=True)
    if core.poll() is not None or result.returncode or not result.stdout.startswith(expected):
        raise RuntimeError(f"Core doctor failed; inspect {log} and transcript.txt")


# 通过输入框提交命令，并校验这次操作新增的日志行
async def submit(
    app: BtTuiApp, pilot: Pilot[None], evidence: TextIO, command: str, expected: str,
) -> None:
    prompt = app.query_one("#prompt", ChatTextArea)
    selector = "#log-view Static.log-line"
    previous = len(app.query(selector))
    print(f"> {command}", file=evidence, flush=True)
    prompt.insert(command)
    await pilot.press("enter")

    # 等待新的输出，避免把前一个命令的结果当作本次证据
    def response() -> str:
        rows = list(app.query(selector).results(Static))
        return str(rows[previous].content) if len(rows) > previous else ""

    actual = await wait_for(pilot, response, f"a response to {command!r}")
    print(actual, file=evidence, flush=True)
    if actual != expected:
        raise RuntimeError(f"{command!r} showed {actual!r}, expected {expected!r}")


# 检查记忆指令的显示结果和 SQLite 中的写入与删除
async def memory_journey(
    app: BtTuiApp, pilot: Pilot[None], home: Path, artifacts: Path, evidence: TextIO,
) -> None:
    # 以只读连接确认已提交到数据库的记忆内容
    def stored_facts() -> list[tuple[str]]:
        database = (home / ".bt" / "memory.sqlite3").as_uri()
        with closing(sqlite3.connect(f"{database}?mode=ro", uri=True)) as db:
            return db.execute("SELECT text FROM memory_entries").fetchall()

    await submit(app, pilot, evidence, "/memory list", "No project memories found.")
    await submit(app, pilot, evidence, f"/memory remember {FACT}", "Saved project memory #1.")
    saved = stored_facts()
    print(f"SQLite after remember: {saved!r}", file=evidence, flush=True)
    if saved != [(FACT,)]:
        raise RuntimeError(f"Unexpected saved rows: {saved!r}")
    await submit(app, pilot, evidence, "/memory list", f"#1 [fact] {FACT}")
    await submit(app, pilot, evidence, "/memory search Quartz", f"#1 [fact] {FACT}")
    app.save_screenshot(filename="memory-search.svg", path=str(artifacts))
    await submit(app, pilot, evidence, "/memory search unfindable", "No project memories found.")
    await submit(app, pilot, evidence, "/memory forget 1", "Deleted project memory #1.")
    await submit(app, pilot, evidence, "/memory list", "No project memories found.")
    remaining = stored_facts()
    print(f"SQLite after forget: {remaining!r}", file=evidence, flush=True)
    if remaining:
        raise RuntimeError(f"Unexpected remaining rows: {remaining!r}")


# 检查宽窄屏中的可见控件位置，并保留混排文本和补全菜单的截图
async def layout_journey(
    app: BtTuiApp, pilot: Pilot[None], artifacts: Path, evidence: TextIO,
) -> None:
    await submit(
        app, pilot, evidence, f"/memory remember {LAYOUT_FACT}", "Saved project memory #1.",
    )
    prompt = app.query_one("#prompt", ChatTextArea)
    for width, height in LAYOUT_SIZES:
        await pilot.resize_terminal(width, height)
        await submit(app, pilot, evidence, "/memory list", f"#1 [fact] {LAYOUT_FACT}")
        await pilot.pause()
        app.save_screenshot(filename=f"text-{width}x{height}.svg", path=str(artifacts))
        print("> /mem", file=evidence, flush=True)
        prompt.insert("/mem")
        await wait_for(pilot, lambda: len(app.query(SlashCompleteWidget)), "memory completion")
        await pilot.pause()

        regions = {
            "header": app.query_one("#header").region,
            "log": app.query_one("#log-view").region,
            "completion": app.query_one(SlashCompleteWidget).region,
            "prompt": prompt.region,
        }
        screen = app.screen.region
        print(f"{width}x{height}: {regions}", file=evidence, flush=True)
        app.save_screenshot(filename=f"completion-{width}x{height}.svg", path=str(artifacts))
        if screen.size != (width, height):
            raise RuntimeError(f"Terminal resize did not take effect: {screen.size}")
        for name, region in regions.items():
            if not region.width or not region.height or not screen.contains_region(region):
                raise RuntimeError(f"{name} falls outside {width}x{height}: {region}")
        for (above, upper), (below, lower) in pairwise(regions.items()):
            if upper.bottom > lower.y:
                raise RuntimeError(f"{above} overlaps {below} at {width}x{height}")
        await pilot.press("escape", "ctrl+u")


# 从独立用户目录读取会话元数据，并核对生命周期状态
def check_session(home: Path, moment: str, expected: str, evidence: TextIO) -> None:
    (metadata,) = (home / ".bt" / "sessions").glob("*/meta.json")
    session = json.loads(metadata.read_text(encoding="utf-8"))
    print(f"Session {moment}: {session['status']}", file=evidence, flush=True)
    if session["status"] != expected:
        raise RuntimeError(f"Expected a {expected} session {moment}, got {session['status']!r}")


# 挂载正式 TUI，执行指定操作并核对退出后的会话状态
async def drive(
    journey: str, port: int, home: Path, artifacts: Path, evidence: TextIO,
) -> None:
    app = BtTuiApp(HOST, port)
    async with app.run_test(size=(105, 32)) as pilot:
        prompt = app.query_one("#prompt", ChatTextArea)
        header = app.query_one("#header", Label)
        await wait_for(
            pilot, lambda: not prompt.disabled and "ready" in str(header.content), "ready",
        )
        print(f"TUI header: {header.content}", file=evidence, flush=True)
        app.save_screenshot(filename="ready.svg", path=str(artifacts))
        check_session(home, "at startup", "active", evidence)

        if journey == "memory":
            await memory_journey(app, pilot, home, artifacts, evidence)
        elif journey == "layout":
            await layout_journey(app, pilot, artifacts, evidence)
        elif journey == "skills":
            print("> /verify-proj", file=evidence, flush=True)
            prompt.insert("/verify-proj")
            await wait_for(pilot, lambda: len(app.query(SlashCompleteWidget)), "skill completion")
            app.save_screenshot(filename="skills.svg", path=str(artifacts))
            await pilot.press("enter")
            if prompt.text.strip() != "/verify-project":
                raise RuntimeError(f"Unexpected skill completion: {prompt.text!r}")
            print(f"Completed input: {prompt.text!r}", file=evidence, flush=True)
        print("> Ctrl+Q", file=evidence, flush=True)
        await pilot.press("ctrl+q")

    check_session(home, "after quit", "closed", evidence)


# 为每次验证分配隔离的环境，并在退出时回收本次启动的进程
def main() -> None:
    parser = argparse.ArgumentParser(description="Exercise BTClaude without a model API")
    parser.add_argument(
        "journey", choices=("connection", "memory", "skills", "layout", "terminal"),
        default="memory", nargs="?",
    )
    journey = parser.parse_args().journey
    if Path(bt_claude.__file__).resolve().parent != ROOT / "src" / "bt_claude":
        raise SystemExit("Use the Python environment for this BTClaude checkout.")
    if journey == "terminal" and not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("Run the terminal journey from an interactive terminal.")

    output = ROOT / "runs" / "verification"
    output.mkdir(parents=True, exist_ok=True)
    artifacts = Path(mkdtemp(prefix=f"{journey}-", dir=output))
    print(f"Evidence: {artifacts}", flush=True)
    log = artifacts / "core.log"
    with (
        TemporaryDirectory(prefix="scratch-", dir=output) as scratch,
        (artifacts / "transcript.txt").open("w", encoding="utf-8") as evidence,
        log.open("wb") as daemon_log,
    ):
        home = Path(scratch) / "home"
        workspace = Path(scratch) / "project"
        home.mkdir()
        skills = workspace / ".bt" / "skills"
        skills.mkdir(parents=True)
        config = Path(scratch) / "config.toml"
        config.write_text("[memory]\nenabled = true\n[trace]\nenabled = false\n", encoding="utf-8")
        if journey == "skills":
            (skills / "verify-project.md").write_text(
                "Inspect the verification project.", encoding="utf-8",
            )
        with socket.socket() as reservation:
            reservation.bind((HOST, 0))
            port = reservation.getsockname()[1]
        env = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith(("ANTHROPIC_", "BT_"))
        }
        env.update(
            HOME=str(home), USERPROFILE=str(home), BT_CONFIG=str(config),
            BT_HOST=HOST, BT_PORT=str(port), BT_LOG_FILE="", PYTHONUTF8="1",
        )
        command = [sys.executable, "-m", "bt_claude.core"]
        core = subprocess.Popen(
            command, cwd=workspace, env=env, stdout=daemon_log, stderr=subprocess.STDOUT,
        )
        try:
            print(f"Core PID {core.pid} at {HOST}:{port}", file=evidence, flush=True)
            doctor(core, workspace, env, port, log, evidence)
            if journey == "terminal":
                tui_env = {**env, "BT_TUI_LOG_FILE": str(artifacts / "tui.log")}
                print("Opening BTClaude in this terminal. Press Ctrl+Q to exit.", flush=True)
                subprocess.run(
                    [sys.executable, "-m", "bt_claude.tui"], cwd=workspace, env=tui_env, check=True,
                )
                check_session(home, "after quit", "closed", evidence)
            else:
                asyncio.run(drive(journey, port, home, artifacts, evidence))
        finally:
            core.terminate()
            try:
                core.wait(timeout=5)
            except subprocess.TimeoutExpired:
                core.kill()
                core.wait(timeout=5)
    print(f"PASS: {journey}. Scratch removed.", flush=True)


if __name__ == "__main__":
    main()

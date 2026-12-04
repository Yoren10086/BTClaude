# BTClaude 功能与行为验证清单

源码基线为 `0284a2bd5bea2d87c81bc26cddeb9857c7eb7555`。本清单按入口注册、调用链、参数模型和持久化实现反推。每项给出触发条件、可观察断言和源码定位。本次交付的证据为静态审阅，测试结果由执行 agent 记录。

从 TUI 验证用户操作，从 IPC 验证请求、返回和事件，从 runner、provider 或工具替身验证模型回合和外部交互。涉及文件、持久化审批或项目记忆时，用临时工作区和独立 home。涉及模型的断言优先固定输入、停止原因和工具调用，避免断言开放式生成内容。

规则 ID 可直接用作测试标签。记录规则 ID、输入、实际结果和证据。每一行中的并列结果可独立断言。末尾的 `EDGE` 条目记录实现缺口或意外行为，适合单列调查和回归用例。

## 01 配置与 Core

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| CFG-01 | 多个来源设置同一项 | 优先级由低到高为内置默认、用户 ~/.bt/config.toml、当前目录 .bt/config.toml、.env、进程环境变量。已存在的环境变量优先于 .env。`BT_CONFIG` 可取自 .env 或环境，设置后只读指定 TOML。路径支持 ~，文件缺失时跳过。 | [config.py · 96](../src/bt_claude/core/config.py#L96) |
| CFG-02 | 使用默认值 | 127.0.0.1:7437，日志 INFO，默认模型 claude-sonnet-4-6，最多 20 步，审批 60 秒，项目记忆开启，trace 和 LLM payload 记录开启。自动压缩比率 0.8，工具结果截断阈值 8,000 字符，保留 4,000 字符。 | [config.py · 12](../src/bt_claude/core/config.py#L12) |
| CFG-03 | TOML 非法或字段无效 | 解析错误、未知根表及受校验小节的未知键、类型和范围错误均以配置错误退出。根表支持 core、logging、agent、llm、trace、permission、compaction、memory、mcp。MCP 单个服务器条目读取已知字段。 | [config.py · 114](../src/bt_claude/core/config.py#L114)、[config.py · 134](../src/bt_claude/core/config.py#L134) |
| CFG-04 | 覆盖 Core、日志、步数、模型 | 识别 `BT_HOST`、`BT_PORT`、`BT_LOG_LEVEL`、`BT_LOG_FILE`、`BT_LOG_FORMAT`、`BT_MAX_STEPS`、`BT_LLM_DEFAULT_MODEL`。端口须能解析为整数，步数须为正整数。 | [config.py · 329](../src/bt_claude/core/config.py#L329) |
| CFG-05 | 覆盖 trace、审批和压缩 | 识别 `BT_TRACE_ENABLED`、`BT_TRACE_FILE`、`BT_TRACE_INCLUDE_LLM_PAYLOAD`、`BT_PERMISSION_TIMEOUT_S`、`BT_COMPACT_THRESHOLD`、`BT_COMPACT_TOOL_LIMIT`、`BT_COMPACT_TOOL_KEEP`。布尔开关的 0、false、no 忽略大小写。项目记忆开关取 [memory].enabled。 | [config.py · 268](../src/bt_claude/core/config.py#L268)、[config.py · 372](../src/bt_claude/core/config.py#L372) |
| CFG-06 | 输入预算和压缩边界 | `llm.context_window` 为整数且大于 9,216。审批超时非负，自动压缩阈值为 0–1，工具结果 limit、keep 均为正且 keep ≤ limit。 | [config.py · 124](../src/bt_claude/core/config.py#L124)、[config.py · 186](../src/bt_claude/core/config.py#L186)、[config.py · 232](../src/bt_claude/core/config.py#L232)、[base.py · 23](../src/bt_claude/core/llm/base.py#L23) |
| CFG-07 | 全局和项目同时配置 MCP servers | 服务器按加载顺序追加。name 必填，transport 支持 stdio 与 tcp，默认 stdio。TCP 默认 localhost:3000。 | [config.py · 66](../src/bt_claude/core/config.py#L66)、[config.py · 280](../src/bt_claude/core/config.py#L280) |
| CORE-01 | 前台启动 bt-core | 用 Core 启动目录初始化项目范围，加载配置、日志、审批、可选 trace、记忆和 MCP，然后监听 TCP。缺少 Anthropic key 时仍可 Ping、创建会话和操作项目记忆。 | [app.py · 271](../src/bt_claude/core/app.py#L271) |
| CORE-02 | 指定地址端口已有监听者 | 探测 TCP 连接成功时，以 core already running at … 退出。 | [socket_server.py · 68](../src/bt_claude/core/transport/socket_server.py#L68) |
| CORE-03 | 收到已注册的 SIGINT 或 SIGTERM | 取消并等待 Core 跟踪的 `agent.run` 任务，关闭已登记的 MCP 和 IPC 连接，再停止 trace。信号注册依赖平台事件循环。 | [app.py · 359](../src/bt_claude/core/app.py#L359)、[socket_server.py · 86](../src/bt_claude/core/transport/socket_server.py#L86) |

## 02 IPC、订阅与回放

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| IPC-01 | 发送有效 JSON-RPC 请求 | TCP 按行传输 JSON。请求需字符串 id 和 method，jsonrpc 缺省为 2.0，params 缺省为空字典。响应按同一 id 返回 result 或 error。 | [envelope.py · 8](../src/bt_claude/core/bus/envelope.py#L8)、[socket_server.py · 142](../src/bt_claude/core/transport/socket_server.py#L142) |
| IPC-02 | 发送坏 JSON、坏封包、未知 method、错误参数或触发 handler 异常 | 依次返回 `-32700`、`-32600`、`-32601`、`-32602`、`-32603`。前两种 id 为 null。HandlerError 保留业务错误码、消息和 data。 | [envelope.py · 38](../src/bt_claude/core/bus/envelope.py#L38)、[socket_server.py · 142](../src/bt_claude/core/transport/socket_server.py#L142) |
| IPC-03 | 同连接在长请求期间发另一条命令 | 每行在独立任务处理，响应可乱序。SocketClient 按 id 关联请求，审批响应可在 `session.send_message` 完成前处理。 | [socket_server.py · 122](../src/bt_claude/core/transport/socket_server.py#L122)、[socket_client.py · 50](../src/bt_claude/core/transport/socket_client.py#L50) |
| IPC-04 | `core.ping` | 返回 server_version、非负 uptime_ms、UTC ISO received_at。实际 handler 允许省略 client，内部记为 unknown。 | [app.py · 90](../src/bt_claude/core/app.py#L90)、[commands.py · 11](../src/bt_claude/core/bus/commands.py#L11) |
| IPC-05 | `event.subscribe` 设置 topics、scope | 返回 sub- 加 8 位十六进制的 subscription_id 和 replayed_count。匹配任一 fnmatch topic 后，global 接收所有匹配事件，run:&lt;id&gt; 还需 `run_id` 精确相等，其他 scope 无匹配。推送含 kind=event 和 event。 | [app.py · 220](../src/bt_claude/core/app.py#L220)、[ipc_broadcaster.py · 36](../src/bt_claude/core/transport/ipc_broadcaster.py#L36)、[ipc_broadcaster.py · 89](../src/bt_claude/core/transport/ipc_broadcaster.py#L89) |
| IPC-06 | 订阅时设置 replay_from_run | 先查 runs/&lt;`run_id`&gt;/`events.jsonl`，再查用户会话下的同名 run 文件。按文件顺序先推送匹配 topic 的历史，跳过空行及坏 JSON，再登记实时订阅。实时订阅应用 scope。找不到历史返回 0。 | [app.py · 220](../src/bt_claude/core/app.py#L220)、[app.py · 235](../src/bt_claude/core/app.py#L235) |
| IPC-07 | 连接关闭或推送失败 | 服务端移除该 writer 的全部订阅。客户端读循环退出时取消未完成的响应 Future。JSON-RPC 错误映射为保留 code 的 IpcError。 | [socket_server.py · 101](../src/bt_claude/core/transport/socket_server.py#L101)、[ipc_broadcaster.py · 82](../src/bt_claude/core/transport/ipc_broadcaster.py#L82)、[socket_client.py · 62](../src/bt_claude/core/transport/socket_client.py#L62) |
| IPC-08 | 核对方法集合 | 注册 `core.ping`、`agent.run`、`event.subscribe`、`session.create`、`session.send_message`、`session.get_history`、`session.close`、`session.compact`、`permission.respond`、`skill.list`、`memory.remember`、`memory.list`、`memory.search`、`memory.forget`。 | [app.py · 340](../src/bt_claude/core/app.py#L340) |

## 03 会话与运行入口

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| SES-01 | `session.create` 省略参数或指定 `one_shot` | 默认 chat、空标题。接受 chat 或 `one_shot`，初始状态 active。ID 为 sess- 加 12 位十六进制。持久化 ~/.bt/sessions/&lt;id&gt;/`meta.json`，发布 `session.created`。 | [commands.py · 43](../src/bt_claude/core/bus/commands.py#L43)、[manager.py · 58](../src/bt_claude/core/session/manager.py#L58) |
| SES-02 | `session.send_message` 向存在且可用的会话提交一条消息 | 追加用户原文，发布 `session.message_received`，记录 run ID。空标题取首条消息前 40 字符。等待本轮结束后返回 `run_id`，run 结果由事件表示。 | [app.py · 135](../src/bt_claude/core/app.py#L135)、[manager.py · 77](../src/bt_claude/core/session/manager.py#L77) |
| SES-03 | 连续完成 chat 中的多轮消息 | 每轮正常收尾进入 `waiting_for_input`，发布带 `last_run_id` 的 `session.waiting_for_input`。后续发送先发布 `session.resumed`，并读取已存对话和该会话的笔记。 | [manager.py · 77](../src/bt_claude/core/session/manager.py#L77)、[runner.py · 163](../src/bt_claude/core/runner.py#L163) |
| SES-04 | 调用 `agent.run` 或向 `one_shot` 会话发送消息 | `agent.run` 创建 `one_shot`，标题取目标前 40 字符，立即返回分配的 `run_id`，后台执行。`one_shot` 本轮正常收尾后进入 closed 并发布 `session.closed`。 | [app.py · 115](../src/bt_claude/core/app.py#L115)、[manager.py · 107](../src/bt_claude/core/session/manager.py#L107) |
| SES-05 | 并发操作运行中的会话 | 该会话的 send_message、close、compact 锁占用时返回 `-32012`。其他会话有独立锁，get_history 不检查这把锁。 | [manager.py · 77](../src/bt_claude/core/session/manager.py#L77)、[manager.py · 128](../src/bt_claude/core/session/manager.py#L128) |
| SES-06 | 使用未知 ID、已关闭会话或重复 close | 未知 ID 为 `-32010`。已关闭会话拒收消息，返回 `-32011`，仍可读历史。再次 close 会更新时间并再次发布 `session.closed`。 | [manager.py · 77](../src/bt_claude/core/session/manager.py#L77)、[manager.py · 128](../src/bt_claude/core/session/manager.py#L128) |
| SES-07 | 调用 `session.get_history` 并检查 `thread.jsonl` | 按行读取并仅返回 role 和 content，缺失文件返回空列表。跳过坏 JSON、未知角色和不完整工具调用组。完整工具组要求紧邻且调用、结果 ID 多重集合相同。 | [store.py · 60](../src/bt_claude/core/session/store.py#L60)、[store.py · 79](../src/bt_claude/core/session/store.py#L79)、[budget.py · 58](../src/bt_claude/core/compact/budget.py#L58) |
| SES-08 | Core 重启后使用旧会话 ID | 文件保留。旧会话未进入新进程的内存索引，会话方法返回 `-32010`。已有 run 文件可用于回放。 | [manager.py · 40](../src/bt_claude/core/session/manager.py#L40)、[manager.py · 173](../src/bt_claude/core/session/manager.py#L173)、[app.py · 235](../src/bt_claude/core/app.py#L235) |
| SES-09 | 检查 run ID 和持久化位置 | ID 为 UTC YYYYMMDD-HHMMSS- 加 6 位十六进制。会话 run 在 ~/.bt/sessions/&lt;id&gt;/runs/&lt;`run_id`&gt;/，无会话 runner 默认写 runs/&lt;`run_id`&gt;/。每个 run 收集 `events.jsonl`。 | [runs.py · 20](../src/bt_claude/core/runs.py#L20)、[runner.py · 151](../src/bt_claude/core/runner.py#L151) |

## 04 TUI

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| TUI-01 | Core 先离线、后可用 | 启动显示 connecting 并禁用输入。连接拒绝后显示 disconnected，约 2 秒重试。连接成功后订阅事件、请求 Skill 目录、创建 chat，会话 ID 出现在顶部，显示 ready 并启用、聚焦输入。 | [app.py · 533](../src/bt_claude/tui/app.py#L533)、[app.py · 821](../src/bt_claude/tui/app.py#L821) |
| TUI-02 | 断线恢复或使用 bt-tui --replay RUN_ID | 断开时清除连接和会话 ID、禁用输入、结束流式块；重连创建新 chat。--replay 在订阅时传历史 run ID，随后仍建立新会话。 | [__main__.py · 34](../src/bt_claude/tui/__main__.py#L34)、[app.py · 851](../src/bt_claude/tui/app.py#L851)、[app.py · 881](../src/bt_claude/tui/app.py#L881) |
| TUI-03 | 按 Enter 提交或用快捷键换行 | 空白不提交。Alt+Enter、Shift+Enter、Ctrl+J、Super+Enter 在可编辑时换行。有效普通消息去首尾空白，清空输入、追加用户行、禁用输入并显示 running。 | [app.py · 421](../src/bt_claude/tui/app.py#L421)、[app.py · 633](../src/bt_claude/tui/app.py#L633) |
| TUI-04 | 收到结束状态或遇到发送错误 | `session.waiting_for_input` 恢复输入、焦点与 ready。`session.closed` 禁用输入并显示 disconnected。捕获的发送错误显示 send error 并恢复 ready。 | [app.py · 720](../src/bt_claude/tui/app.py#L720)、[app.py · 922](../src/bt_claude/tui/app.py#L922) |
| TUI-05 | 按 Ctrl+Q | 尝试关闭当前会话后退出。捕获关闭失败时显示警告后退出。 | [app.py · 473](../src/bt_claude/tui/app.py#L473)、[app.py · 624](../src/bt_claude/tui/app.py#L624) |
| TUI-06 | 输入 / 或无空格的斜杠命令 | 显示 compact、memory 与 Skill 目录。名称按不区分大小写的子串筛选，无结果时显示 no matching commands。↑↓ 循环，Tab 或 Enter 填入斜杠命令和末尾空格，Esc 收起。目录获取失败时保留两个内置命令，保留命令优先于同名 Skill。 | [app.py · 302](../src/bt_claude/tui/app.py#L302)、[app.py · 413](../src/bt_claude/tui/app.py#L413)、[app.py · 541](../src/bt_claude/tui/app.py#L541) |
| TUI-07 | 提交 /compact | 精确匹配且空闲、有会话时，以空 focus 请求 `session.compact`，显示摘要与预计节省 token 或 compact error。带参数时走普通消息。 | [app.py · 633](../src/bt_claude/tui/app.py#L633)、[app.py · 699](../src/bt_claude/tui/app.py#L699) |
| TUI-08 | 提交 /memory remember、list、search、forget | 走 memory RPC。保存和删除显示 ID；列表和搜索显示 #id [kind] text；无结果显示 No project memories found.；删除不存在项显示 was not found。格式不符显示用法，RPC 错误显示 Project memory error。 | [app.py · 633](../src/bt_claude/tui/app.py#L633)、[app.py · 661](../src/bt_claude/tui/app.py#L661) |
| TUI-09 | 连续收到模型 token 和其他事件 | 相邻 token 写同一块，下一种事件结束该块并渲染 Markdown。随后 token 新建块。日志追加后滚动到底。 | [app.py · 57](../src/bt_claude/tui/app.py#L57)、[app.py · 767](../src/bt_claude/tui/app.py#L767)、[app.py · 908](../src/bt_claude/tui/app.py#L908) |
| TUI-10 | 收到工具开始和同 ID 结果 | 显示工具及摘要、耗时及成功或失败。结束后点击可展开或收起参数和输出。成功的 `note_save` 显示 remembered。 | [app.py · 84](../src/bt_claude/tui/app.py#L84)、[app.py · 998](../src/bt_claude/tui/app.py#L998) |
| TUI-11 | 收到审批请求 | 禁用输入，显示并聚焦选择器。↑/↓ 或 k/j 循环，Enter 确认。y/1、a/2、n/3、d/4 分别为单次允许、始终允许、单次拒绝、始终拒绝。应答引用 `tool_use_id`，超时更新摘要并移除选择器。待审批清空时恢复输入。 | [app.py · 150](../src/bt_claude/tui/app.py#L150)、[app.py · 739](../src/bt_claude/tui/app.py#L739)、[app.py · 1073](../src/bt_claude/tui/app.py#L1073) |
| TUI-12 | 收到 run、step、用量、压缩、Skill、子 agent 或日志事件 | 呈现相应进度及状态。预算超限显示专门提示。用量含输入、输出和 cache read，context 条从 70% 起黄色、85% 起红色。已识别子 run 的 step 和用量省略，工具行缩进。 | [app.py · 789](../src/bt_claude/tui/app.py#L789)、[app.py · 941](../src/bt_claude/tui/app.py#L941)、[app.py · 1025](../src/bt_claude/tui/app.py#L1025)、[app.py · 1116](../src/bt_claude/tui/app.py#L1116) |

## 05 CLI 与日志

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| CLI-01 | bt --version 或缺少子命令 | 版本输出 0.0.1 并跳过加载配置。缺少子命令或 core 子命令时打印帮助并退出 1。run 要求 --goal。 | [pyproject.toml · 11](../pyproject.toml#L11)、[main.py · 17](../src/bt_claude/cli/main.py#L17)、[version.py · 4](../src/bt_claude/cli/commands/version.py#L4) |
| CLI-02 | bt ping | 显示服务版本、运行毫秒数、延迟毫秒数。连接失败或 RPC 错误退出 1。等待回复上限 10 秒。 | [ping.py · 14](../src/bt_claude/cli/commands/ping.py#L14) |
| CLI-03 | bt core status/start/stop | status 用 TCP 探测。start 已连通时显示 already running，或启动后台 Core 并写 ~/.bt/bt-`core.pid`，直接输出 PID。stop 检查 PID、发 SIGTERM 并删除文件；无有效 PID 显示 not running。 | [core.py · 12](../src/bt_claude/cli/commands/core.py#L12) |
| CLI-04 | bt run --goal … | 订阅事件再调用 `agent.run`，输出 token、步骤和工具摘要。收到成功 `run.finished` 退出 0，失败退出 1，连接或 RPC 错误退出 1，外层捕获 KeyboardInterrupt 时退出 130。 | [run.py · 13](../src/bt_claude/cli/commands/run.py#L13)、[run.py · 65](../src/bt_claude/cli/commands/run.py#L65) |
| CLI-05 | bt chat，输入消息后以 EOF 退出 | 订阅事件，创建 chat，忽略空白输入，发送修剪后的消息并显示模型 token 和工具名。EOF 走会话关闭及断开路径。审批等待的限制见 EDGE-07。 | [chat.py · 18](../src/bt_claude/cli/commands/chat.py#L18)、[chat.py · 62](../src/bt_claude/cli/commands/chat.py#L62) |
| CLI-06 | bt trace [RUN_ID] | 按 run ID、--layer、--direction 精确过滤，跳过空行与非法记录。默认彩色摘要，--raw 保留原 NDJSON，--follow 或 -f 在输出已有记录后轮询追加。文件缺失时退出 1。 | [main.py · 34](../src/bt_claude/cli/main.py#L34)、[trace.py · 22](../src/bt_claude/cli/commands/trace.py#L22) |
| CLI-07 | 检查 Core、CLI、TUI 日志 | Core/CLI 默认 stderr 加 ~/.bt/logs/`core.log`，空 `BT_LOG_FILE` 只写 stderr，文件 10 MiB 轮转保留 5 份。`BT_LOG_FORMAT`=json 选择 JSON 样式模板。TUI 只写 `BT_TUI_LOG_FILE` 或 ~/.bt/logs/tui.log，5 MiB 轮转保留 3 份。 | [logging_setup.py · 14](../src/bt_claude/core/logging_setup.py#L14)、[__main__.py · 12](../src/bt_claude/tui/__main__.py#L12) |

## 06 模型调用与 Agent 循环

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| RUN-01 | 每轮 run 开始 | AgentRunner 创建 run 目录和任务目录、初始化对话及上下文，发布 `run.started`，再创建 provider 和工具注册表。首个 step 为 1，每步发布 `step.started`。 | [runner.py · 151](../src/bt_claude/core/runner.py#L151)、[loop.py · 65](../src/bt_claude/core/loop.py#L65) |
| RUN-02 | 组装下一次模型请求 | system 以默认指令或覆盖文本为基础，加入非空的用户全局 ~/.bt/`context.md`、项目 .bt/`context.md`、会话 `notes.md`。传完整工具 schema。当前用户消息保留在历史与本轮工具组之间。 | [runner.py · 163](../src/bt_claude/core/runner.py#L163)、[context.py · 53](../src/bt_claude/core/context.py#L53)、[budget.py · 129](../src/bt_claude/core/compact/budget.py#L129) |
| RUN-03 | 模型返回 tool_use，并含多个工具调用 | 按响应中的顺序执行。先组织 thinking、文本和 tool_use 块，再将本步工具结果作为一条 user 消息，带匹配的 `tool_use_id`。工具失败以 is_error 标记交还模型，循环可继续。 | [loop.py · 133](../src/bt_claude/core/loop.py#L133)、[context.py · 41](../src/bt_claude/core/context.py#L41) |
| RUN-04 | 模型返回工具块但停止原因不是 tool_use | 工具不执行，返回对应错误结果。`max_tokens` 使用“输出限制导致调用未完成”的错误信息。 | [loop.py · 175](../src/bt_claude/core/loop.py#L175) |
| RUN-05 | 模型 `end_turn`、步数耗尽、请求超限、provider 出错或循环取消 | `end_turn` 优先于同一步的步数上限并返回最终文本，缺省为空。其余原因分别为 `exceeded_max_steps`、`context_budget_exceeded`、`llm_error`、cancelled。预算拒绝会发布 `step.finished`，普通 provider 异常直接终止该步。取消向上层传播。 | [loop.py · 96](../src/bt_claude/core/loop.py#L96)、[loop.py · 143](../src/bt_claude/core/loop.py#L143)、[runner.py · 241](../src/bt_claude/core/runner.py#L241) |
| RUN-06 | 会话 run 含工具批次或取消 | 只把本轮新消息追加到 thread。工具调用及结果作为完整组记录；批次未完成就取消时保留此前已经完成的组。正常收尾将 `run.finished` 的 status、reason、steps 写入事件流。 | [loop.py · 133](../src/bt_claude/core/loop.py#L133)、[context.py · 41](../src/bt_claude/core/context.py#L41)、[runner.py · 241](../src/bt_claude/core/runner.py#L241) |
| LLM-01 | 使用生产 Anthropic provider | 使用配置的单一模型，发布 strategy=static 的 `llm.model_selected`。无 `ANTHROPIC_API_KEY` 时模型 run 以 `llm_error` 收尾。请求带输出上限 8,192，system 与最后一个工具 schema 标为 ephemeral，有工具时才传 tools。 | [provider.py · 45](../src/bt_claude/core/llm/provider.py#L45)、[provider.py · 74](../src/bt_claude/core/llm/provider.py#L74)、[runner.py · 201](../src/bt_claude/core/runner.py#L201) |
| LLM-02 | 成功流式响应含工具、thinking 和用量 | 首个尝试发布 `llm.token`，累计成功尝试的文本作为最终响应，提取工具调用与 thinking / redacted_thinking，保留签名或数据。最终发布 input/output/cache read/cache creation 和 context_pct，用量比率以输入预算为分母。 | [provider.py · 101](../src/bt_claude/core/llm/provider.py#L101)、[provider.py · 133](../src/bt_claude/core/llm/provider.py#L133) |
| LLM-03 | 流中遇到指定的 HTTPX 网络错误或模型长度错误 | RemoteProtocolError、ReadError、ConnectError 总计最多 3 次尝试，等待 1 秒、2 秒。重试尝试不重复发 token。HTTP 413 或符合上下文错误文案的 400/422 映射到 ContextBudgetExceeded。其他 API 状态错误向循环传播。 | [provider.py · 22](../src/bt_claude/core/llm/provider.py#L22)、[provider.py · 104](../src/bt_claude/core/llm/provider.py#L104) |

## 07 请求预算与手动压缩

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| CTX-01 | 计算模型输入预算 | 默认上下文窗口为 200,000，扣输出 8,192 和保留量 1,024，输入硬上限 190,784。使用配置窗口时同样扣减。估算覆盖 system、消息和工具 schema，按 UTF-8 文本启发式估计。 | [base.py · 23](../src/bt_claude/core/llm/base.py#L23)、[budget.py · 37](../src/bt_claude/core/compact/budget.py#L37) |
| CTX-02 | 历史中的字符串工具结果超过 limit | 模型请求副本里仅保留 keep 字符并附省略说明。恰好等于 limit 时不截断。保留原始 thread，工具事件保存工具交还的结果。 | [budget.py · 129](../src/bt_claude/core/compact/budget.py#L129)、[budget.py · 191](../src/bt_claude/core/compact/budget.py#L191)、[invocation.py · 154](../src/bt_claude/core/tools/invocation.py#L154) |
| CTX-03 | 请求估算达到软阈值 | 先丢低优先级记忆，再丢末尾 Skill 候选。自动压缩开启时依次缩减最旧历史轮和较早的本轮完整组，保留当前输入与最新完整组。历史摘录最多 1,200 字符，仍超软阈值时继续缩短。没有额外的模型摘要调用，也不覆盖 thread。 | [budget.py · 129](../src/bt_claude/core/compact/budget.py#L129) |
| CTX-04 | `auto_threshold`=0，或请求最终超过硬上限 | 0 禁用自动历史压缩，仍做工具结果截断、完整组校验和硬限制。最终估算大于硬限制时，在发模型请求前失败；等于上限可发送。自动移除组数增加时发 `context.compacted`。 | [budget.py · 148](../src/bt_claude/core/compact/budget.py#L148)、[loop.py · 98](../src/bt_claude/core/loop.py#L98) |
| CTX-05 | `session.compact` 对已知且空闲的会话执行 | Core 有摘要 provider 时，用现有历史和可选 focus 生成摘要，不传工具。超预算先尝试用较短历史摘录，仍超限则 `-32022`。无 provider 为 `-32020`，模型普通异常或空摘要为 `-32021`，原 thread 保留。 | [manager.py · 140](../src/bt_claude/core/session/manager.py#L140)、[compactor.py · 118](../src/bt_claude/core/compact/compactor.py#L118) |
| CTX-06 | 手动压缩返回非空摘要 | 已有 thread 改名为 `thread_<UTC 时间戳>.jsonl.bak`。当前文件写入用户角色的摘要和固定的助手确认。返回 summary_tokens 和非负 saved_tokens。原 run 事件和笔记仍可读取。 | [manager.py · 140](../src/bt_claude/core/session/manager.py#L140)、[store.py · 112](../src/bt_claude/core/session/store.py#L112) |

## 08 工具调度与内置文件工具

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| TOOL-01 | 建立根 run 工具注册表 | 包含 `read_file`、bash、`write_file`、`list_dir`、`task_create`、`task_update`、`task_list`、`task_get`。绑定会话时注册 `note_save`，有可用记忆 store 时注册 `search_memory`，并加入 `spawn_agent`、`agent_result`、已发现的 MCP 工具；加载 Skill 会改变本轮可见和可调用的集合。同名工具在注册表覆盖。 | [runner.py · 87](../src/bt_claude/core/runner.py#L87)、[loop.py · 75](../src/bt_claude/core/loop.py#L75)、[registry.py · 12](../src/bt_claude/core/tools/registry.py#L12) |
| TOOL-02 | 调用未知工具、错误参数或正确工具 | 先发布 `tool.call_started`，再查工具并用已定义的 params_model 验证，之后才查审批。未知工具为 `runtime_error`；模型校验失败为 `schema_error`。成功发布含输出和耗时的 `tool.call_finished`。 | [invocation.py · 63](../src/bt_claude/core/tools/invocation.py#L63) |
| TOOL-03 | 工具返回 `runtime_error`、`rate_limited`、`schema_error`、timeout 或审批拒绝 | 前两类最多 3 次尝试，退避 2 秒、4 秒，失败事件带 attempt 1–3。每次执行通用上限 120 秒。`schema_error`、timeout、`permission_denied` 不重试。审批每个调用只检查一次。 | [invocation.py · 27](../src/bt_claude/core/tools/invocation.py#L27)、[invocation.py · 105](../src/bt_claude/core/tools/invocation.py#L105)、[invocation.py · 144](../src/bt_claude/core/tools/invocation.py#L144) |
| TOOL-04 | `read_file` 读取正常、空或超大文件 | 返回 UTF-8 文本，非法字节替换，空文件返回空字符串。超过 512 KiB 读取结果保留前 512 KiB 并加 [truncated]。缺失文件报错。 | [read_file.py · 36](../src/bt_claude/core/tools/builtin/read_file.py#L36) |
| TOOL-05 | `write_file` 写入新文件、已有文件或超大小内容 | 自动创建父目录，覆盖已有文件，返回 UTF-8 编码后的字节数。内容大小 ≤ 1 MiB 可写，超过则返回错误且不写文件。 | [write_file.py · 42](../src/bt_claude/core/tools/builtin/write_file.py#L42) |
| TOOL-06 | `list_dir` 查看目录树 | 默认路径 .、深度 2，可用深度 1–4，总条目至多 200。包含隐藏项，按 is_file 与名称排序，递归打印目录。达到显示上限时可出现 truncated 行。缺失目录或传文件路径报错。 | [list_dir.py · 13](../src/bt_claude/core/tools/builtin/list_dir.py#L13)、[list_dir.py · 43](../src/bt_claude/core/tools/builtin/list_dir.py#L43) |
| TOOL-07 | 三个文件工具的路径含 .. 组件 | 拒绝调用。产品描述要求相对路径，路径边界的实现限制见 EDGE-10。 | [read_file.py · 36](../src/bt_claude/core/tools/builtin/read_file.py#L36)、[write_file.py · 42](../src/bt_claude/core/tools/builtin/write_file.py#L42)、[list_dir.py · 43](../src/bt_claude/core/tools/builtin/list_dir.py#L43) |
| TOOL-08 | bash 执行无副作用的 shell 命令 | 使用 Core 进程的系统 shell，合并 stdout/stderr，UTF-8 非法字节替换。空成功输出为 [no output]，非零退出码产生 [exit N] 与错误结果。默认 60 秒，参数只接受 1–120 秒；内部超时终止子进程并返回 timeout。输出超 64 KiB 触发截断分支。 | [bash.py · 9](../src/bt_claude/core/tools/builtin/bash.py#L9)、[bash.py · 42](../src/bt_claude/core/tools/builtin/bash.py#L42) |
| TOOL-09 | `note_save` 保存会话笔记 | 内容去首尾空白，空内容返回错误。成功追加到会话 `notes.md`，标题带 UTC 时间及 run ID，返回 saved。下轮同会话的 system prompt 读取笔记。 | [note_save.py · 32](../src/bt_claude/core/tools/builtin/note_save.py#L32)、[store.py · 131](../src/bt_claude/core/session/store.py#L131)、[context.py · 53](../src/bt_claude/core/context.py#L53) |

## 09 工具审批

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| PERM-01 | 工具审批管理器采用默认策略 | `read_file`、`list_dir`、`note_save`、`load_skill`、`search_memory` 默认允许。bash、`write_file` 和其它未登记的工具默认询问，包括上层注册的任务、子 agent 和 MCP 工具。 | [policy.py · 40](../src/bt_claude/core/permissions/policy.py#L40)、[manager.py · 64](../src/bt_claude/core/permissions/manager.py#L64) |
| PERM-02 | 组合 Bash 规则及已缓存决策 | 优先级依次为 `deny_patterns`、工作区外操作启发式强制询问、会话缓存、持久缓存、`allow_patterns`、工具默认。正则规则和启发式作用于 bash。正则由注入的 ToolPolicy 提供，Core 默认规则的正则列表为空。 | [manager.py · 64](../src/bt_claude/core/permissions/manager.py#L64)、[policy.py · 15](../src/bt_claude/core/permissions/policy.py#L15) |
| PERM-03 | 工具进入 ASK，或者审批超时 | 发布 `permission.requested`，含工具、参数、预览、会话、run 和调用 ID。正超时时间到期返回 timeout；0 表示持续等待。拒绝或超时不执行工具，返回 `permission_denied`。 | [manager.py · 114](../src/bt_claude/core/permissions/manager.py#L114)、[invocation.py · 105](../src/bt_claude/core/tools/invocation.py#L105) |
| PERM-04 | 用 `permission.respond` 提交单次或始终决策 | allow_once 和 always_allow 放行，deny_once 和 always_deny 拒绝。始终决策缓存到会话和 daemon，并写入 ~/.bt/`policy.toml` 的 [always]；下次启动加载。持久化写入失败记录异常，进程内决策仍生效。单次决策不写缓存。 | [app.py · 149](../src/bt_claude/core/app.py#L149)、[manager.py · 148](../src/bt_claude/core/permissions/manager.py#L148)、[storage.py · 8](../src/bt_claude/core/permissions/storage.py#L8) |
| PERM-05 | 检查事件与 RPC 结果 | 人工放行发 `permission.granted`，人工拒绝或超时发 `permission.denied`。`auto_allow`、`auto_deny` 不发对应审批结果事件，自动拒绝仍有 `tool.call_failed`。RPC 返回 ok=true；未知或已结束的调用 ID 记录警告。 | [invocation.py · 105](../src/bt_claude/core/tools/invocation.py#L105)、[app.py · 149](../src/bt_claude/core/app.py#L149)、[manager.py · 148](../src/bt_claude/core/permissions/manager.py#L148) |

## 10 项目记忆

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| MEM-01 | 同一个 home 用不同项目根启动 Core | 记录写在 ~/.bt/memory.sqlite3，schema 版本 1。每个项目以 resolve 后再 normcase 的工作区根为范围，增查删均按范围隔离。同一路径重启后仍能读取已提交记录。 | [app.py · 271](../src/bt_claude/core/app.py#L271)、[app.py · 306](../src/bt_claude/core/app.py#L306)、[store.py · 44](../src/bt_claude/core/memory/store.py#L44)、[store.py · 66](../src/bt_claude/core/memory/store.py#L66) |
| MEM-02 | `memory.remember` 提交新事实或已有记录 | 去首尾空白后要求 1–4,000 字符。kind 可为 fact、preference、constraint、decision，默认 fact。NFKC、casefold、折叠空白后的文本相同则更新同一 ID 的文本、类别与更新时间，保留创建时间。返回 entry。 | [commands.py · 119](../src/bt_claude/core/bus/commands.py#L119)、[store.py · 92](../src/bt_claude/core/memory/store.py#L92)、[lexical.py · 10](../src/bt_claude/core/lexical.py#L10) |
| MEM-03 | 同项目并发保存相同事实，或已达 1,000 条 | 数据库唯一约束和写事务避免重复行。配额按项目，满额拒绝新增，找得到同规范化键的更新仍可提交。 | [store.py · 66](../src/bt_claude/core/memory/store.py#L66)、[store.py · 101](../src/bt_claude/core/memory/store.py#L101) |
| MEM-04 | `memory.list` 或 `memory.search` | list 默认 20，search 默认 10，limit 是 1–1,000 的严格整数。list 按 updated_at、id 降序。返回 entries，每项含 id、text、kind、created_at、updated_at。 | [commands.py · 131](../src/bt_claude/core/bus/commands.py#L131)、[store.py · 129](../src/bt_claude/core/memory/store.py#L129) |
| MEM-05 | 用中英文、有命中或无命中的查询搜索 | query 去首尾空白后要求 1–4,000 字符。词法匹配用规范化词，汉字支持单字和相邻二字。要求至少一个词重叠。按重叠词数量、是否含规范化完整查询、更新时间、ID 依次降序，无词或无重叠返回空列表。 | [store.py · 143](../src/bt_claude/core/memory/store.py#L143)、[lexical.py · 14](../src/bt_claude/core/lexical.py#L14) |
| MEM-06 | `memory.forget` 指定存在、不存在或异项目记录 | ID 是 1 到 2^63−1 的严格整数。只删当前项目命中的记录，返回 deleted=true；未命中为 false。四类 memory RPC 都拒绝未知字段和不合规类型。 | [commands.py · 124](../src/bt_claude/core/bus/commands.py#L124)、[store.py · 164](../src/bt_claude/core/memory/store.py#L164) |
| MEM-07 | 内存关闭、不可用或配额耗尽 | RPC 分别为 `-32030`、`-32031`、`-32032`。关闭时不注册 `search_memory` 和自动召回。数据库不可用可使显式调用失败，自动召回捕获失败后给本轮空结果，允许其他运行路径继续。 | [app.py · 184](../src/bt_claude/core/app.py#L184)、[runner.py · 77](../src/bt_claude/core/runner.py#L77)、[recall.py · 45](../src/bt_claude/core/memory/recall.py#L45) |
| MEM-08 | 正常 run 与项目记忆有词法关联 | 用目标前 4,000 字符查询，最多取 5 条，在当前用户输入附加标为历史数据的结构化文本块，整块遵守约 2,000 字符上限。给模型的 system 要求遵守当前请求与项目规则。召回只影响请求，随预算可移除。显式激活 Skill 的 run 跳过初始自动召回。 | [loop.py · 65](../src/bt_claude/core/loop.py#L65)、[recall.py · 14](../src/bt_claude/core/memory/recall.py#L14)、[context.py · 53](../src/bt_claude/core/context.py#L53)、[budget.py · 111](../src/bt_claude/core/compact/budget.py#L111) |
| MEM-09 | 模型调用 `search_memory` | 查询作用于当前项目，默认最多返回 10 条；命中返回历史数据标签及结构化记录，无命中提示 No matching project memories.，存储不可用返回工具错误。该工具只查询；项目记忆写入、删除通过 memory RPC。 | [tool.py · 15](../src/bt_claude/core/memory/tool.py#L15)、[app.py · 195](../src/bt_claude/core/app.py#L195) |

## 11 Skill 发现与激活

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| SKL-01 | 同名 Skill 存在于多个来源 | 项目 .bt/skills 优先于 ~/.bt/skills，再到内置目录。每个目录先查 &lt;name&gt;.md，再查 &lt;name&gt;/SKILL.md。名称由文件名或目录名确定。名称格式与解析后文件位置必须通过校验。 | [loader.py · 13](../src/bt_claude/core/skills/loader.py#L13)、[loader.py · 101](../src/bt_claude/core/skills/loader.py#L101) |
| SKL-02 | 调用 `skill.list` | 返回按名称排序的 name、description、tags。只读 frontmatter，跳过无效条目及解析后相同文件。允许无 frontmatter 的 Markdown。命令拒绝额外参数。 | [loader.py · 136](../src/bt_claude/core/skills/loader.py#L136)、[app.py · 175](../src/bt_claude/core/app.py#L175)、[commands.py · 104](../src/bt_claude/core/bus/commands.py#L104) |
| SKL-03 | 加载正文、元数据或带参模板 | frontmatter 上限 16,000 字节，正文上限 8,000 字符。读取描述、tags、allowed_tools，渲染时替换全部 $ARGUMENTS。目录中出现只证明元数据可读，正文在加载时校验。 | [loader.py · 42](../src/bt_claude/core/skills/loader.py#L42)、[loader.py · 75](../src/bt_claude/core/skills/loader.py#L75)、[loader.py · 184](../src/bt_claude/core/skills/loader.py#L184) |
| SKL-04 | 消息以合法且可加载的 /&lt;skill&gt; 开头 | 参数取命令名后的原文片段，渲染后的 Skill 正文替换基础 system 指令，仍追加全局、项目与会话上下文。用户消息保留斜杠内容。发布 `skill.invoked`，含名称与显式参数。未知或无法加载的名称继续走普通消息。 | [runner.py · 275](../src/bt_claude/core/runner.py#L275)、[context.py · 53](../src/bt_claude/core/context.py#L53)、[tool.py · 18](../src/bt_claude/core/skills/tool.py#L18) |
| SKL-05 | 普通输入和 Skill 元数据匹配 | 候选最多 5 个，按名称完整出现、名称词重叠、标签词重叠、描述词重叠顺序评分，最后按名称排序。候选只给模型名称及描述前 200 字符。模型可用 `load_skill` 按名加载。 | [loader.py · 165](../src/bt_claude/core/skills/loader.py#L165)、[loop.py · 69](../src/bt_claude/core/loop.py#L69) |
| SKL-06 | 模型单独调用 `load_skill` | 成功后清除候选，正文以 Active Skill 加入 system，替换参数用当前目标，`skill.invoked` 的 arguments 为空。未知或无效 Skill 作为工具错误返回。`load_skill` 同批与其他调用出现时整批 `schema_error`，所有调用都不执行。 | [tool.py · 38](../src/bt_claude/core/skills/tool.py#L38)、[loop.py · 160](../src/bt_claude/core/loop.py#L160) |
| SKL-07 | 显式或模型激活 Skill 后再次请求模型 | 当前 run 仅一个激活 Skill。非空 allowed_tools 与已有工具取交集，schema 和实际调用共用过滤后的注册表，`load_skill` 被移除。空 allowed_tools 保留其它工具。新 run 重新计算激活状态。 | [loop.py · 75](../src/bt_claude/core/loop.py#L75)、[registry.py · 20](../src/bt_claude/core/tools/registry.py#L20)、[runner.py · 151](../src/bt_claude/core/runner.py#L151) |
| SKL-08 | 加载四个内置 Skill | init 指示调查项目并写 .bt/`context.md`；review 指示按严重、建议、可选输出；summarize 指示通过 `note_save` 保存摘要；orchestrate 指示按 planner、executor、reviewer 三阶段编排。可确定验证加载、工具允许清单及发送的 prompt，执行内容依赖模型输出。 | [init.md · 1](../src/bt_claude/core/skills/builtin/init.md#L1)、[review.md · 1](../src/bt_claude/core/skills/builtin/review.md#L1)、[summarize.md · 1](../src/bt_claude/core/skills/builtin/summarize.md#L1)、[orchestrate.md · 1](../src/bt_claude/core/skills/builtin/orchestrate.md#L1) |

## 12 子 agent 与任务

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| SUB-01 | 模型调用 `spawn_agent` | description、prompt 必填，run_in_background 默认 false，subagent_type 默认空。子 run 使用传入 prompt 开始，无父对话、笔记和任务列表。沿用 provider、最大步数、审批管理、预算设置、会话 ID，使用自己的 Skill 状态、记忆召回查询和 .tasks。 | [tool.py · 44](../src/bt_claude/core/subagent/tool.py#L44)、[tool.py · 117](../src/bt_claude/core/subagent/tool.py#L117)、[tool.py · 233](../src/bt_claude/core/subagent/tool.py#L233) |
| SUB-02 | 指定子 agent profile | 按 .bt/agents、~/.bt/agents、内置查找同名 TOML。首个存在文件解析失败或找不到 profile 时用默认子 agent。profile system_prompt 可覆盖基础指令，非空 allowed_tools 限制子工具注册。model 字段解析但子 run 沿用父 provider。 | [loader.py · 17](../src/bt_claude/core/agents/loader.py#L17)、[tool.py · 128](../src/bt_claude/core/subagent/tool.py#L128)、[tool.py · 233](../src/bt_claude/core/subagent/tool.py#L233) |
| SUB-03 | 核对内置角色工具集合 | planner 注册 `read_file`、`list_dir`、`task_create`、`task_update`；executor 注册 bash、`read_file`、`write_file`、`list_dir`、`task_update`、`task_list`；reviewer 注册 `read_file`、`list_dir`、bash。普通子 agent 还可能由循环附加 `load_skill`。 | [planner.toml](../src/bt_claude/core/agents/builtin/planner.toml)、[executor.toml](../src/bt_claude/core/agents/builtin/executor.toml)、[reviewer.toml](../src/bt_claude/core/agents/builtin/reviewer.toml)、[loop.py · 75](../src/bt_claude/core/loop.py#L75) |
| SUB-04 | 前台启动子 run 或达到深度边界 | 等待子 run 完成并返回文本或失败结果。成功无文本有固定提示。根可派生两层，最内层注册表不再添加 `spawn_agent` / `agent_result`；构造深度 ≥2 的工具直接拒绝。 | [tool.py · 117](../src/bt_claude/core/subagent/tool.py#L117)、[tool.py · 186](../src/bt_claude/core/subagent/tool.py#L186)、[tool.py · 272](../src/bt_claude/core/subagent/tool.py#L272) |
| SUB-05 | 后台启动并调用 `agent_result` | 立即返回含 `run_id` 的信息。查询未完成返回 still running，未知 ID、已取消、抛异常返回工具错误，完成返回文本或固定的空结果提示。查询作用域取决于发起者共享的后台任务注册表。 | [tool.py · 169](../src/bt_claude/core/subagent/tool.py#L169)、[tool.py · 299](../src/bt_claude/core/subagent/tool.py#L299)、[registry.py · 8](../src/bt_claude/core/subagent/registry.py#L8) |
| SUB-06 | 观察子 run 的事件和文件 | 子循环事件桥接到父 bus。`subagent.started` 带子、父 run ID 和描述，`subagent.finished` 带状态。每个子 run 有自己的 `events.jsonl` 与 .tasks，位于父 run 所属的 runs 目录。 | [tool.py · 140](../src/bt_claude/core/subagent/tool.py#L140)、[tool.py · 186](../src/bt_claude/core/subagent/tool.py#L186)、[tool.py · 212](../src/bt_claude/core/subagent/tool.py#L212) |
| TASK-01 | `task_create` 创建一条任务 | 每个 run 的 .tasks 独立。ID 从文件中最大 ID 加一，无任务从 1 开始。新任务为 pending，写 task_&lt;id&gt;.json。subject 必填，description 和 blocked_by 可省略。创建时依赖 ID 必须已存在。 | [runner.py · 179](../src/bt_claude/core/runner.py#L179)、[manager.py · 14](../src/bt_claude/core/task/manager.py#L14)、[manager.py · 42](../src/bt_claude/core/task/manager.py#L42)、[task_create.py · 40](../src/bt_claude/core/tools/builtin/task_create.py#L40) |
| TASK-02 | `task_get` 或 `task_list` | get 返回任务 JSON，未知 ID 报错。list 以 ID 升序显示 [ ]、[>]、[x] 和存在的依赖，空列表返回 No tasks.。 | [manager.py · 30](../src/bt_claude/core/task/manager.py#L30)、[manager.py · 94](../src/bt_claude/core/task/manager.py#L94)、[task_get.py · 27](../src/bt_claude/core/tools/builtin/task_get.py#L27) |
| TASK-03 | `task_update` 状态或依赖 | 允许 pending、in_progress、completed；其它值报错。添加依赖去重，移除指定依赖。标记 completed 时从依赖项中过滤该 ID，并更新受影响任务的更新时间。更新成功返回 JSON。 | [manager.py · 70](../src/bt_claude/core/task/manager.py#L70)、[manager.py · 104](../src/bt_claude/core/task/manager.py#L104)、[task_update.py · 48](../src/bt_claude/core/tools/builtin/task_update.py#L48) |

## 13 MCP 工具连接

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| MCP-01 | 配置 stdio 或 TCP MCP server 后启动 Core | 启动阶段依次连接。stdio 需要 command，合并当前环境和显式 env，传 args 并持续读 stderr；TCP 连接给定 host/port。发 initialize，协议版本 2024-11-05，发 notifications/initialized，再 tools/list。某个 server 启动失败记录并跳过。 | [server.py · 19](../src/bt_claude/core/mcp/server.py#L19)、[server.py · 54](../src/bt_claude/core/mcp/server.py#L54)、[client.py · 41](../src/bt_claude/core/mcp/client.py#L41) |
| MCP-02 | 成功发现并调用外部工具 | 向根 Agent 注册为 &lt;server&gt;__&lt;tool&gt;，使用远端描述和 inputSchema 或空对象 fallback。发送 tools/call 时使用原始名称、arguments。响应只拼接 text 项，其余内容略过。默认仍走工具审批。 | [runner.py · 142](../src/bt_claude/core/runner.py#L142)、[tool.py · 9](../src/bt_claude/core/mcp/tool.py#L9)、[client.py · 81](../src/bt_claude/core/mcp/client.py#L81)、[policy.py · 50](../src/bt_claude/core/permissions/policy.py#L50) |
| MCP-03 | MCP 收到空行、通知、错误或失去连接 | 读行等待 30 秒，跳过空行、不合法 JSON、服务器通知与不匹配响应 ID。同连接调用串行，比较 ID 时兼容字符串/数字。RPC error、超时、EOF 等由适配工具映射为工具错误，通用重试规则适用。 | [client.py · 148](../src/bt_claude/core/mcp/client.py#L148)、[client.py · 197](../src/bt_claude/core/mcp/client.py#L197)、[tool.py · 24](../src/bt_claude/core/mcp/tool.py#L24) |
| MCP-04 | Core 正常关闭已登记 MCP client | TCP 关闭 writer，stdio 停止 stderr 任务并终止子进程，等待最多 5 秒后尝试 kill。单个连接关闭失败时记录并继续。 | [client.py · 119](../src/bt_claude/core/mcp/client.py#L119)、[server.py · 44](../src/bt_claude/core/mcp/server.py#L44) |

## 14 事件、日志与诊断记录

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| OBS-01 | 检查当前代码发布的业务事件 | 会话发布 `session.created`、message_received、resumed、`waiting_for_input`、closed；运行发布 `run.started`、finished 及 `step.started`、finished；工具发布 `tool.call_started`、call_finished、call_failed。另有 `llm.model_selected`、token、usage，`permission.requested`、granted、denied，`skill.invoked`、`subagent.started`、finished、`context.compacted`。字段以事件模型为准。 | [events.py · 14](../src/bt_claude/core/bus/events.py#L14)、[manager.py · 58](../src/bt_claude/core/session/manager.py#L58)、[runner.py · 199](../src/bt_claude/core/runner.py#L199)、[loop.py · 86](../src/bt_claude/core/loop.py#L86) |
| OBS-02 | 订阅 EventBus 或读取 `events.jsonl` | 总线按注册顺序等待订阅者。文件以 UTF-8 JSONL 追加，每条写后刷新，文件退出后停止追加。写入失败记录异常。根 run 接入共享总线时的事件范围见 EDGE-12。 | [bus.py · 10](../src/bt_claude/core/events/bus.py#L10)、[writer.py · 14](../src/bt_claude/core/events/writer.py#L14)、[runner.py · 181](../src/bt_claude/core/runner.py#L181) |
| OBS-03 | 启用 trace 检查记录内容 | 默认追加 ~/.bt/traces/daemon.jsonl，以队列写入，正常停止等队列排空。IPC 记录 command/response/error/push，事件层记录 event，LLM 记录调用及成功响应。常见字段有 ts、direction、layer、kind、`run_id`、step、client_id、data，各记录按来源填充。 | [config.py · 19](../src/bt_claude/core/config.py#L19)、[app.py · 100](../src/bt_claude/core/app.py#L100)、[socket_server.py · 156](../src/bt_claude/core/transport/socket_server.py#L156)、[ipc_broadcaster.py · 65](../src/bt_claude/core/transport/ipc_broadcaster.py#L65)、[writer.py · 9](../src/bt_claude/core/trace/writer.py#L9) |
| OBS-04 | 将 trace.include_llm_payload 设为 false | LLM 请求记录消息数、工具数，响应记录停止原因、用量和延迟。设为 true 时还有消息、工具 schema、system、响应文本、工具调用。该开关作用于 LLM trace 包装器，IPC 和事件仍按各自记录逻辑写入。 | [provider.py · 35](../src/bt_claude/core/trace/provider.py#L35)、[app.py · 100](../src/bt_claude/core/app.py#L100)、[socket_server.py · 156](../src/bt_claude/core/transport/socket_server.py#L156) |
| OBS-05 | 检查声明但无通常入口发布者的事件 | `core.started` 和 `log.line` 有 schema，TUI 可渲染 `log.line`。当前 Core 启动写普通日志，生产发布调用链中未发现两者的发布点。 | [events.py · 8](../src/bt_claude/core/bus/events.py#L8)、[events.py · 102](../src/bt_claude/core/bus/events.py#L102)、[app.py · 355](../src/bt_claude/core/app.py#L355)、[app.py · 1116](../src/bt_claude/tui/app.py#L1116) |

## 15 实现边界与待定验收口径

| ID | 触发条件 | 可观察结果 | 源码 |
| --- | --- | --- | --- |
| EDGE-01 | 多客户端同时活动 | TUI 和 CLI 均订阅 global。TUI 的等待、关闭、审批、输出渲染分支直接消费事件，缺少本会话过滤；CLI run 收到任意 `run.finished` 就结束等待。隔离性需要单独验证。 | [app.py · 851](../src/bt_claude/tui/app.py#L851)、[app.py · 908](../src/bt_claude/tui/app.py#L908)、[run.py · 78](../src/bt_claude/cli/commands/run.py#L78) |
| EDGE-02 | TUI 在运行中断线，随后重连 | 重连创建新会话并恢复控件，断线清理没有显式复位 _busy，待审批及待完成工具映射也没有清空。应检查控件状态与内部忙碌状态是否一致。 | [app.py · 648](../src/bt_claude/tui/app.py#L648)、[app.py · 881](../src/bt_claude/tui/app.py#L881) |
| EDGE-03 | 工具重试期间观察 TUI | 第一次 `tool.call_failed` 就移除对应工具块的待完成映射。之后同一调用 ID 的成功或失败更新可能无法反映在原块。IPC 事件及文件仍可用于判断最终结果。 | [invocation.py · 186](../src/bt_claude/core/tools/invocation.py#L186)、[app.py · 1009](../src/bt_claude/tui/app.py#L1009) |
| EDGE-04 | 对 closed 会话调用 compact，或核对手动压缩事件 | compact 检查会话存在、锁和 provider；当前没有 closed 状态检查。RPC 使用 compact_messages 后改写 thread；发布 `context.compacted` 及写 summary_*.md 的 Compactor.compact 是独立方法，手动入口未调用。 | [manager.py · 140](../src/bt_claude/core/session/manager.py#L140)、[compactor.py · 86](../src/bt_claude/core/compact/compactor.py#L86) |
| EDGE-05 | 配置 [llm].router 或 profile model | 配置可读取 router 字符串和 profile model，但 Anthropic 调用选定静态模型，子 agent 沿用父 provider。当前没有独立的成本或规则路由、按角色选模型。 | [config.py · 186](../src/bt_claude/core/config.py#L186)、[provider.py · 74](../src/bt_claude/core/llm/provider.py#L74)、[loader.py · 39](../src/bt_claude/core/agents/loader.py#L39)、[tool.py · 148](../src/bt_claude/core/subagent/tool.py#L148) |
| EDGE-06 | 审批仍在等待时客户端断开 | SocketServer 断线只清理 writer 和订阅，PermissionManager.cancel_session 目前没有生产调用点。已挂起的审批通常由当前超时处理；timeout_s=0 时不会自动超时。 | [socket_server.py · 101](../src/bt_claude/core/transport/socket_server.py#L101)、[manager.py · 135](../src/bt_claude/core/permissions/manager.py#L135)、[manager.py · 193](../src/bt_claude/core/permissions/manager.py#L193) |
| EDGE-07 | 通过 bt chat 或 bt run 触发需要审批的工具 | chat 打印审批提示，但主输入循环等待同步 `session.send_message` 返回，待审批输入只有返回读 stdin 才能消费。run 未订阅或响应 `permission.*`。完整审批交互以 TUI 或能在同一连接并发发 RPC 的客户端验证。 | [chat.py · 87](../src/bt_claude/cli/commands/chat.py#L87)、[run.py · 89](../src/bt_claude/cli/commands/run.py#L89)、[app.py · 720](../src/bt_claude/tui/app.py#L720) |
| EDGE-08 | 在同会话的新一轮中查询上轮的后台子 run | Core 的 runner_factory 每轮新建 AgentRunner，注册表属于 runner 实例。此前 run 的 ID 不保证跨轮可查询。后台任务正常返回但子 `context.status`=failed 时，`agent_result` 仍可返回成功的空文本提示，因为它只检查 asyncio Task 状态。 | [app.py · 316](../src/bt_claude/core/app.py#L316)、[runner.py · 82](../src/bt_claude/core/runner.py#L82)、[tool.py · 323](../src/bt_claude/core/subagent/tool.py#L323) |
| EDGE-09 | 更新任务依赖与状态时检查约束 | create 校验依赖 ID 存在。update 添加新依赖不检查目标是否存在、自依赖或循环，也不以阻塞项为空作为状态迁移条件。blocked_by 在当前实现是记录字段。 | [manager.py · 42](../src/bt_claude/core/task/manager.py#L42)、[manager.py · 70](../src/bt_claude/core/task/manager.py#L70) |
| EDGE-10 | 根据工具参数说明判断文件访问边界 | 文件工具的实现仅检查 .. 路径组件，Bash 的审批判断是命令字符串启发式。不能把相对路径说明或审批策略当成文件系统隔离保证。文件行为只在自己的临时目录中验证。 | [read_file.py · 36](../src/bt_claude/core/tools/builtin/read_file.py#L36)、[write_file.py · 42](../src/bt_claude/core/tools/builtin/write_file.py#L42)、[list_dir.py · 43](../src/bt_claude/core/tools/builtin/list_dir.py#L43)、[policy.py · 15](../src/bt_claude/core/permissions/policy.py#L15) |
| EDGE-11 | MCP 返回应用层失败或依赖能力扩展 | 客户端处理 JSON-RPC error；当前 tools/call 分支只拼接 result.content 中的 text，未检查 result.isError。连接实现限 stdio、TCP；工具发现发生在启动阶段。 | [client.py · 41](../src/bt_claude/core/mcp/client.py#L41)、[client.py · 93](../src/bt_claude/core/mcp/client.py#L93)、[client.py · 147](../src/bt_claude/core/mcp/client.py#L147)、[server.py · 19](../src/bt_claude/core/mcp/server.py#L19) |
| EDGE-12 | 两个根 run 在同一 Core 内重叠执行 | 根 run 的 EventWriter 订阅共享 EventBus，写入时未按自身 `run_id` 筛选，重叠时日志可能混入同一总线的其他事件。回放按文件和 topic 读取，不验证每行的 `run_id`。 | [runner.py · 181](../src/bt_claude/core/runner.py#L181)、[writer.py · 31](../src/bt_claude/core/events/writer.py#L31)、[app.py · 235](../src/bt_claude/core/app.py#L235) |
| EDGE-13 | 长命令断线或长时间收不到回复 | SocketClient.send_command 没有默认 RPC 等待上限。Core 为每条命令创建独立任务，连接清理不等同于取消这些任务。CLI run 等待完成事件时未绑定连接终止信号。 | [socket_client.py · 50](../src/bt_claude/core/transport/socket_client.py#L50)、[socket_server.py · 101](../src/bt_claude/core/transport/socket_server.py#L101)、[run.py · 104](../src/bt_claude/cli/commands/run.py#L104) |
| EDGE-14 | 将权限决策 RPC 当成严格枚举接口 | decision 参数在模型中为普通字符串。只有 allow_once 和 always_allow 放行，其它字符串按拒绝处理且未知值不产生持久决策。当前 handler 以 `tool_use_id` 关联等待项。 | [commands.py · 82](../src/bt_claude/core/bus/commands.py#L82)、[app.py · 149](../src/bt_claude/core/app.py#L149)、[manager.py · 148](../src/bt_claude/core/permissions/manager.py#L148) |
| EDGE-15 | 用旧协议文档或内置 Skill 提示作断言 | WIRE_PROTOCOL.md 的章节未覆盖当前 `permission.respond`、`permission.*`、`subagent.*`，这些行为可在 handler 和模型中定位。summarize 提示提到 key，但 `note_save` 接口只有 content。TUI 退出绑定为 Ctrl+Q，横幅写的是 Ctrl+C。 | [WIRE_PROTOCOL.md](../WIRE_PROTOCOL.md)、[app.py · 340](../src/bt_claude/core/app.py#L340)、[events.py · 153](../src/bt_claude/core/bus/events.py#L153)、[summarize.md](../src/bt_claude/core/skills/builtin/summarize.md)、[note_save.py · 9](../src/bt_claude/core/tools/builtin/note_save.py#L9)、[app.py · 473](../src/bt_claude/tui/app.py#L473) |
| EDGE-16 | 针对大小边界断言精确输出 | bash 根据原始字节数决定是否截断，但对解码后字符串切片，因而 64 KiB 并非最终 UTF-8 输出的严格上限。事件与 MCP 读循环设置 64 MiB 的流限制；不把超限后的连接恢复当作契约。 | [bash.py · 69](../src/bt_claude/core/tools/builtin/bash.py#L69)、[socket_server.py · 45](../src/bt_claude/core/transport/socket_server.py#L45)、[socket_client.py · 13](../src/bt_claude/core/transport/socket_client.py#L13)、[client.py · 39](../src/bt_claude/core/mcp/client.py#L39) |

## 仓库内的验证入口索引

下表供测试 agent 查找现有用例。是否通过及覆盖到哪条规则，以后续执行时的实际断言为准。

| 规则主题 | 可复用的现有测试 |
| --- | --- |
| Core、IPC、订阅和回放 | [Ping 与协议错误](../tests/integration/test_ping_roundtrip.py)、[双进程和回放](../tests/integration/test_s2_dual_process.py)、[广播过滤](../tests/unit/test_ipc_broadcaster.py) |
| 会话与持久化 | [会话 IPC](../tests/integration/test_s4_session_ipc.py)、[会话状态](../tests/unit/test_session_manager.py)、[thread 与笔记](../tests/unit/test_session_store.py) |
| TUI、项目记忆和 Skill 目录 | [TUI 渲染](../tests/unit/test_tui_app.py)、[真实 Core 与 TUI](../tests/integration/test_project_memory_tui.py)、[记忆隔离和并发](../tests/unit/test_project_memory.py)、[Skill 激活](../tests/unit/test_skill_activation.py) |
| 模型、循环和预算 | [provider 替身](../tests/unit/test_llm_provider.py)、[循环](../tests/unit/test_loop.py)、[请求预算](../tests/unit/test_request_budget.py)、[摘要器](../tests/unit/test_compactor.py)、[真实模型端到端](../tests/integration/test_run_e2e.py) |
| 工具与审批 | [工具调用](../tests/unit/test_invocation.py)、[重试](../tests/unit/test_tool_retry.py)、[审批管理](../tests/unit/test_permission_manager.py)、[runner 审批流程](../tests/integration/test_s5_permission_flow.py) |
| 子代理、任务、MCP 和 trace | [子 agent](../tests/unit/test_spawn_agent_tool.py)、[任务](../tests/unit/test_task_manager.py)、[MCP 工具适配](../tests/unit/test_mcp_tool.py)、[trace provider](../tests/unit/test_tracing_provider.py) |

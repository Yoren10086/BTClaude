# BTClaude 分层架构

| 层 | 模块与职责 |
| --- | --- |
| 入口 | 用户通过 `bt run`、`bt chat` 和斜杠命令提交任务。`bt trace` 查看运行记录。`bt-tui` 提供终端交互。 |
| 协议 | 客户端和 `bt-core` 通过 TCP 逐行传输 JSON-RPC 2.0 消息。`event.subscribe` 按主题订阅事件。 |
| 核心运行时 | `bt-core` 运行常驻进程。`SocketServer` 负责连接和消息分发，`CoreApp` 注册命令，`SessionManager` 管理会话，`AgentRunner` 装配每轮运行。 |
| Agent 能力 | `AgentLoop` 驱动模型推理、工具调用与结果回填。LLM Provider 支持流式响应、重试和提示缓存。`ToolRegistry` 注册文件、shell、任务等工具。 |
| 治理与记忆 | Pydantic 校验工具参数，`PermissionManager` 处理审批。`thread.jsonl` 保存对话，`notes.md` 保存会话笔记，`memory.sqlite3` 存储项目记忆。请求预算检查和 `/compact` 管理上下文。 |
| 扩展 | Skills 支持斜杠调用、候选发现和工具白名单。子代理按角色在独立上下文执行。MCP 客户端发现并调用外部工具。 |
| 结果与证据 | TUI 渲染文本、工具事件和审批。`events.jsonl` 记录每轮运行，trace 保留 IPC 与模型调用时间线。会话文件位于 `~/.bt/sessions`。 |

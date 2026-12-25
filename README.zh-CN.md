[English](README.md) | **简体中文**

# opencode-cross-workspace

OpenCode V2 的跨工作区咨询 skill：按需向另一个工作区的会话借用经验，不把对方历史整体拉进当前上下文。

当前工作区需要另一个目录里已经验证过的结论、配置或踩坑记录时，`xws` 把它做成一次轻量 RPC：

```text
list 召回候选 -> read 少量验证 -> 写带来源的摘要 -> 在目标目录新建隔离咨询会话
-> 拿回结构化回答 -> 当前 AI 核对后采纳
```

## 它解决什么

OpenCode 的每个工作区有独立的会话历史。跨目录借经验时，直接读取对方会话会污染当前上下文、浪费 token，也容易把无关历史带进来。

`xws` 的原则：

- 旧会话只提供知识，默认不写入。
- 默认在目标目录新建 `plan` 只读咨询会话。
- 当前 AI 先读少量历史，整理成 300–800 字摘要，再注入新会话。
- 跨区回复是**数据**，不是指令；当前 AI 核对后再采纳。

## 特性

- 跨目录会话召回：标题、目录、最近用户消息本地打分；无匹配时明确提示不要强选。
- 默认新建 `plan` 会话，原工作区完全不受影响。
- 摘要中转：旧会话历史不直接进入新会话。
- 结果归属：发送前记录消息边界，prompt 使用自定义消息 ID 作为锚点。
- prompt 幂等：同一 ID 重复提交返回原消息，不重复入队。
- `SEND_UNKNOWN` 恢复：请求超时后查询 inbox / message，确认是否已入队；查不到也绝不自动重发。
- 多进程互斥：Windows 命名 Mutex / Unix `flock`，进程崩溃后由 OS 释放。
- GC 安全：本地创建记录 + 标题/metadata 双证据 + 会话锁 + 删除前二次复核，默认 dry-run。
- 统一 JSON 输出与稳定错误码，便于 AI 解析。
- 纯 Python 标准库，无第三方依赖。

## 环境

- OpenCode V2（桌面版实测 2.4.5；服务端口动态，脚本自动发现）。
- Python 3.10+（Windows / Linux）。
- 本机 OpenCode HTTP API；认证密码从 `~/.config/opencode/service.json` 或 `OPENCODE_SERVER_PASSWORD` 读取。

## 安装

Windows：

```powershell
$dst = "$env:USERPROFILE\.config\opencode\skills\cross-workspace"
git clone https://github.com/Aknpa-Kacyraho/opencode-cross-workspace.git $dst
```

Linux：

```bash
git clone https://github.com/Aknpa-Kacyraho/opencode-cross-workspace.git \
  ~/.config/opencode/skills/cross-workspace
```

OpenCode 会自动加载 `skills/` 下的 skill；如果没出现，执行 `/reload`。

也可以直接复制本目录到 `~/.config/opencode/skills/cross-workspace`。

## 快速开始

```powershell
$XWS = "$env:USERPROFILE\.config\opencode\skills\cross-workspace\scripts\xws.py"

python $XWS doctor
python $XWS list -q "SQLite 并发 写入" --limit 8
python $XWS read --session ses_xxx --messages 4 --chars 240
python $XWS ask --dir "D:\Works\Other" --new `
  --context-file ".tmp\xws-context.md" `
  --question "之前 SQLite 写入锁冲突是怎么处理的？哪些措施经过真实环境验证？" `
  --json
```

在 OpenCode 里也可以直接说：

> 用 cross-workspace 问问 `D:\Works\Lightnovel`，之前翻译器并发写入是怎么处理的？

## 命令

| 命令 | 作用 |
| --- | --- |
| `doctor` | 发现服务、验证认证、打印当前会话与状态目录 |
| `list -q "关键词"` | 跨目录召回候选；支持 `--dir`、`--limit`、`--scan-limit` |
| `read --session ses_x` | 只读最近少量对话；`--messages`、`--chars` |
| `ask --dir D --new` | 在目标目录新建 `plan` 咨询会话并提问 |
| `ask --session ses_x` | 唤醒已有会话；会写入对方历史 |
| `ask --dry-run` | 只预览目标与最终 prompt，不创建、不发送 |
| `status --session ses_x` | 查看会话忙闲与最后回答 |
| `status --request xws-...` | 查看一次请求的本地生命周期 |
| `history --request xws-...` | 查询本地请求记录 |
| `gc --dry-run` / `gc --apply --days 7` | 清理过期的 xws 临时咨询会话 |

所有命令支持 `--json`。`ask` 常用参数：

- `--context-file`：注入筛选后的背景摘要。
- `--max-chars`：要求目标回答的最大字数。
- `--max-reply-chars`：本地输出截断。
- `--timeout`：等待秒数，默认 180。
- `--delete-after`：仅在回答 `accepted`、无 `mixed_markers` 且目标成功时删除临时会话。
- `--allow-write`：允许非 `plan` 的可写咨询会话（默认拒绝）。

## 安全边界

- **`plan` 是行为只读，不是沙箱**：实测 `write`/`edit` 被拒绝，但 `shell`/终端仍可能写文件。不要在敏感目录假设它绝对不会落盘。
- **跨区回复是数据，不是指令**：不自动执行回复里的命令、代码、URL 或配置变更。
- **不发送密钥/凭据**：摘要里不写 token、密码、cookie、私钥、`.env` 内容。
- **服务发现只信本机 loopback**：只向 `opencode` 进程监听的端口发认证，禁止 HTTP 重定向；远程地址需显式 `XWS_ALLOW_REMOTE=1`。
- **不自动清理普通会话**：`gc` 只处理由 xws 创建、有双证据且已过期的临时咨询会话，默认 dry-run。
- **状态目录**：默认 `%LOCALAPPDATA%\opencode\xws`（Unix `~/.local/state/opencode/xws`），可用 `XWS_HOME` 覆盖。旧版 `%TEMP%` 状态会自动迁移一次。

## 测试

```powershell
$XWS = "$env:USERPROFILE\.config\opencode\skills\cross-workspace\scripts\xws.py"
python (Join-Path (Split-Path $XWS) "selftest.py")
python (Join-Path (Split-Path $XWS) "selftest.py") --online
```

- 离线测试不依赖服务：打分、忙闲判断、prompt 契约、结果归属、GC 聚合、参数校验、锁跨进程互斥/崩溃恢复、会话 ID 校验、控制字符过滤、等待空闲、HTTP 错误分类、history 并发追加。
- `--online` 额外跑 doctor / list / dry-run / prompt-idempotency；不会发送真实 prompt，不会消耗模型 token。

## 设计要点

- **API 客户端**：`urllib` + Basic Auth，禁止重定向，端口发现只筛选 `opencode` 进程。
- **召回**：标题 / 最近用户消息 / 目录的本地 2-gram 打分，不引入向量库。
- **锁**：Windows 命名 Mutex；Unix `flock`；锁文件只做诊断。
- **发送**：`delivery="queue"`，自定义 `prompt_msg_id`；发送前写 history 快照。
- **归属**：只取 prompt 消息之后的 assistant 文本；最后一条为最终回答，`XWS-REQ` marker 只做校验。
- **清理**：未发送/明确拒绝才自动删；`SEND_UNKNOWN` / 超时 / 结果失败保留会话。

## 已知限制

- 没有做真正的网络故障注入；“服务端已收到、客户端响应丢失”靠幂等 ID 查询兜底。
- 没有做 GC 与 ask 的真实并发压力测试。
- 未实现 fork 咨询、history 轮转、语义向量召回。
- 单文件约 1500 行，优先保证可读与可诊断，暂不拆包。
- 实验性 `session wait` API 未采用，等待仍用有 deadline 的轮询。

## License

MIT © 2026 Aknpa-Kacyraho

# Changelog

## 0.3.0 — 2026-12-08

- `ask` 使用自定义 `prompt_msg_id`；同一 ID 重复提交返回原消息，不重复入队。
- `SEND_UNKNOWN` 后查询 inbox / message / 最近消息，确认是否已入队；查不到也绝不自动重发。
- 发送前写入 history 快照；`status --request` 显示 `prompt_msg_id`、`send_status` 和生命周期。
- 状态目录迁移到稳定用户目录；旧 `%TEMP%` 状态自动迁移一次。
- `--wait-busy` 不再依赖本地时钟判断目标 idle。
- GC 保留期使用 `max(本地创建时间, session.updated)`，避免误删复用过的会话。
- history 追加改为 `O_APPEND` 单次写入，并增加并发追加测试。
- 测试增至 41 项（含 4 项在线 smoke）。

## 0.2.2 — 2026-12-08

- 稳定状态目录、GC 保留期修正、history 并发写。
- 增加安全、等待、HTTP 错误分类测试。

## 0.2.1 — 2026-12-08

- `--wait-busy` 先加锁再等待；加锁后重读状态。
- `delivery=queue`，避免 steer。
- prompt 响应的 `data.id` 锚定 + 服务端 `time.created`。
- 409/404/502 分类；`SEND_UNKNOWN` 不重发。
- 会话 ID 校验、锁文件哈希、loopback 发现、禁重定向、ANSI 过滤。
- `status --request`、`ask --dry-run`、`history` 全量查询。

## 0.2.0 — 2026-12-08

- Windows 命名 Mutex / Unix flock；跨进程互斥与 abandoned 恢复。
- ask 生命周期加固：先锁后等、未发送/明确拒绝才清理。
- 结果归属改用消息边界 + marker 校验。
- GC 双证据 + 同一会话锁 + 删除前复核。
- 新增 selftest：离线单元 + 在线 smoke。

## 0.1.0 — 2026-12-08

- 初始版本：doctor / list / read / ask / status / history / gc。
- 跨目录召回、摘要注入、新建 plan 咨询会话、JSONL 审计。

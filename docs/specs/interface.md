# Agent Memory L3 接口契约（v3.0）

- Status: active
- Owner layer: project_docs
- Applies when: 实现、测试或调用 CLI、规则文档格式、会话摘要、多宿主同步与安装自检接口。
- Avoid when: 只需高层原则或边界；先读 [L1 公理](axioms.md) 与 [L2 拓扑](topology.md)。
- Last verified: 2026-12-04
- Evidence: [Core contract](../../specs/agent-memory-core-v1.md)、[Global instruction sync v1](../../specs/global-instruction-sync-v1.md)、[Public distribution v1](../../specs/public-distribution-v1.md)、[ADR 0086](../decisions/0086-v3-four-host-isomorphic-convergence.zh.md)

## CLI 命令面

所有 JSON 输出均采用 `agent_memory_result_v1`（退出码 `0` 表示成功或幂等无变更，`1` 表示失败；追加 `--format human` 输出简洁终端文本）：

```text
agent-memory sync   [--dry-run | --apply] [--plan-hash <sha256>]
                    [--source <dir>] [--codex-home <dir>] [--pi-agent-dir <dir>]
                    [--claude-home <dir>] [--antigravity-home <dir>] [--state-dir <dir>]
                    [--adopt-existing HOST=SHA256]...
                    [--unenroll-claude | --unenroll-antigravity]
agent-memory instructions sync ...          # sync 的兼容别名

agent-memory rule list   [--target global_agents|project_agents] [--state-dir <dir>]
agent-memory rule plan   (--from-json <json-or-file-or--> [--supersedes <rule_id>]... [--target-file <path>]
                          | --revoke <rule_id> [--target-file <path>]) [--state-dir <dir>]
agent-memory rule apply  --from-json <json-or-file-or--> --plan-hash <sha256> [--supersedes <rule_id>]... [--state-dir <dir>]
agent-memory rule revoke <rule_id> --plan-hash <sha256> [--state-dir <dir>]
agent-memory rule preview ...               # rule plan 的兼容别名
agent-memory rule deploy  ...               # rule apply 的兼容别名

agent-memory digest [--workspace <dir>] [--host all|codex|pi|claude|antigravity]
                    [--days <1..90>] [--limit <1..30>]

agent-memory setup  [--apply] [--global-rules-source <dir>] [--rebind-global-rules-source] [--state-dir <dir>]
agent-memory doctor [--state-dir <dir>]
```

安装在 `~/.agents/skills/lly-memory/scripts/agent-memory.py` 与 `~/.claude/skills/lly-memory/scripts/agent-memory.py` 的自包含入口以 `daily_only=True` 运行，暴露 `{rule,digest,doctor}`，无需外部 `PYTHONPATH` 或 `site-packages`（支持 `python -B -S` 执行）。

## 七字段规则输入与持久化格式

`rule plan` / `rule apply` 接收精确七字段 JSON 对象：

```json
{
  "trigger": "何时适用（单行、非空、无控制字符）",
  "action": "执行什么行为（单行、非空、无控制字符）",
  "skip_boundary": "何时跳过或例外（单行、非空、无控制字符）",
  "scope": "project | global",
  "why": "为什么能减少未来重复纠正（<= 4096 B，不持久化）",
  "evidence": "当前任务事实依据（<= 4096 B，不持久化）",
  "instruction_target": "project_agents | global_agents"
}
```

- `scope` 与 `instruction_target` 必须匹配（`project <-> project_agents`、`global <-> global_agents`）。
- 只有派生 `rule_id`（`rule_<12-hex>`）与 `When / Do / Skip` 持久化到 `AGENTS.md` 受管块 `<!-- agent-memory:confirmed-rules:start -->` ... `<!-- agent-memory:confirmed-rules:end -->` 中；`why` 与 `evidence` 永不落盘。
- 受管块外字节逐字节不变；单规则上限 `1,024 B`（UTF-8 LF），整块上限 `8,192 B`（目标物理换行）。

## 只读预览（`rule plan`）与 `plan_hash` 锁内校验

`rule plan` 零写操作，返回 `rule_plan_v2` 负载并附带确定性 `plan_hash`：

- `status`: `"ready"` | `"noop"` | `"blocked"`
- `operation`: `"deploy"` | `"replace"` | `"consolidate"` | `"revoke"` | `"noop"` | `"blocked"`
- `plan_hash`: 覆盖目标标识、操作类型、提案/规则标识、`supersedes`、`target_before_sha256` 与 `target_after_sha256` 的 64 位十六进制 SHA-256（`blocked` 时为 `null`）
- `before_bytes`, `projected_bytes`, `budget_bytes` (`8192`), `capacity`, `budget_bar`, `diff`, `replaced_rules`

`rule apply` 与 `rule revoke` 在 `lock_paths()` 排他锁内重算计划并核验 `--plan-hash`：
- 若目标文件或任一已接入宿主的全局投影在预演后发生变更，立即拒绝写入并返回 `stale_plan` 或 `global_instruction_drift`；
- 若 Antigravity 已接入，全局变更在落盘前预先校验双文件切分单文件 `<= 24,000 B`（超限返回 `antigravity_rule_size_exceeded`）。

## 全局多端同写与 `sync` 双源边界

- **全局规则写入 / 撤销**：校验 `editable_source_root/global/AGENTS.md` 与 `instruction-sync.json` 中所有已接入本机宿主（Codex、Pi、Claude、Antigravity `01/02`）处于零漂移对齐态后，在同一把排他锁与恢复日志保护下原子更新本机可编辑源与全部已接入本机宿主文件，刷新 `bindings` 摘要并返回 `publication_required: true`（离线立即在本机四端生效，另行推送私有 Git 仓以供他机同步）。
- **四宿主远端同步（`agent-memory sync`）**：从 `origin/main` 隔离 clone 读取已发布提交；若传入本地可编辑签出 `--source <dir>`，自动记录 `editable_source_root` 且后续无参 `sync` 保留该路径；若 `editable_source_root` 存在未提交改动（`instruction_source_dirty`）或未推送提交（`instruction_source_unpublished`），拒绝用远端旧快照覆盖本地规则。

## 工作区有界会话摘要（`agent-memory digest`）

`agent-memory digest` 纯只读运行，默认限定于 `--workspace`（缺省为 `--cwd` 或当前目录）的规范物理路径：

- 扫描匹配该工作区的 Codex（`~/.codex/sessions`）、Pi（`~/.pi/agent/sessions`，沿最新叶节点回溯 `parentId` 过滤废弃分支）、Claude Code（`~/.claude/projects`）与 Antigravity 转录日志，永不直连 T3 `statev2.sqlite`（返回 `t3_mcp_hint` 提示在 T3 内优先调用原生 `t3_thread_*` MCP）。
- 输出结构化会话列表（时间、宿主、首尾用户诉求与关键结论摘录），自动脱敏 API Key / Token / Bearer 凭据并限制单条摘录长度。

## 安装迁移与健康检查（`setup` / `doctor`）

- `setup --apply`：只读预检未完成恢复日志（`pending_transaction_present`）；核验旧版四宿主 `memory.sqlite` 无未入源规则后将 `global_instruction_binding` 迁入 `instruction-sync.json`；以 `os.mkdir()` 将 `lly-memory` 安装至 `~/.agents/skills/lly-memory` 与 `~/.claude/skills/lly-memory`（附 `source.json` 回执）；精确移除 `~/.codex/hooks.json` 中已登记的 Sidecar `runtime-hook`（完整保留其他钩子）、旧 `~/.codex/skills/agent-memory` 与已迁移的旧 SQLite/运行时文件。
- `doctor`：只读校验无未完成事务、`lly-memory` 技能与 `-B -S` 自包含入口可用、无残留旧钩子/旧重复技能，以及全局可编辑源与各已接入宿主的字节/摘要一致性。

## 关键错误码

| 错误码 | 含义 |
| --- | --- |
| `invalid_request` / `invalid_proposal` | 参数、命令或七字段负载不合法 |
| `stale_plan` / `instruction_drift` | `plan_hash` 与当前锁内重读状态不一致 |
| `instruction_capacity_exceeded` | 单条超 `1,024 B` 或受管块超 `8,192 B` |
| `instruction_target_shadowed` | 存在非空 `AGENTS.override.md` 屏蔽目标 |
| `global_binding_missing` / `global_instruction_drift` | 未绑定可编辑全局源，或源与已接入宿主失去一致性 |
| `unpublished_legacy_rule_detected` | 旧版宿主目标或快照含未写入可编辑源的规则，阻断清理以防丢规 |
| `pending_transaction_present` | 检测到未完成规则或同步恢复日志，已保留原件并阻断 |
| `migration_required` | 检测到 pre-Core-v1 旧库，须先经 `v0.8.0` 两跳升级 |
| `instruction_cleanup_required` | 写入已提交，仅恢复日志清理待重试（`operation_committed=true`） |
| `antigravity_rule_size_exceeded` | Antigravity 任一拆分规则文件超出 `24,000 B` |
| `release_resolution_blocked` | Release 不可变性、签名/校验和或清单核验未通过 |

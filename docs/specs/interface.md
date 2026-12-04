# Agent Memory L3 接口契约（v2.0）

- Status: active
- Owner layer: project_docs
- Applies when: 实现、测试或调用 CLI、Hook、规则文档格式、同步协议与薄安装入口。
- Avoid when: 只需高层原则或边界；先读 [L1 公理](axioms.md) 与 [L2 拓扑](topology.md)。
- Last verified: 2026-12-04
- Evidence: [Core v1 contract](../../specs/agent-memory-core-v1.md)、[Global instruction sync v1](../../specs/global-instruction-sync-v1.md)、[Public distribution v1](../../specs/public-distribution-v1.md)、[ADR 0085](../decisions/0085-v2-ablation-and-core-convergence.zh.md)

## CLI 命令面

公共命令面（所有 JSON 输出均采用 `agent_memory_result_v1`；退出码 `0` 表示成功或幂等无变更，`1` 表示失败；追加 `--format human` 可输出人类可读终端视图）：

```text
agent-memory sync [--dry-run | --apply] [--plan-hash <sha256>]
                  [--source <dir>] [--codex-home <dir>] [--pi-agent-dir <dir>]
                  [--claude-home <dir>] [--antigravity-home <dir>] [--state-dir <dir>]
                  [--adopt-existing HOST=SHA256]...
                  [--unenroll-claude | --unenroll-antigravity]
agent-memory instructions sync ...          # sync 的兼容别名

agent-memory rule list   [--target global_agents|project_agents]
agent-memory rule plan   (--from-json <json-or-file-or--> [--supersedes <rule_id>]... [--target-file <path>]
                          | --revoke <rule_id> [--target-file <path>])
agent-memory rule apply  --from-json <json-or-file-or--> --approval-ref <ref> [--supersedes <rule_id>]...
agent-memory rule revoke <rule_id> --approval-ref <ref>
agent-memory rule preview ...               # rule plan 的兼容别名
agent-memory rule deploy  ...               # rule apply 的兼容别名

agent-memory setup  [--apply] [--global-rules-source <dir>] [--rebind-global-rules-source]
agent-memory doctor
```

安装在 `$CODEX_HOME/skills/agent-memory/scripts/agent-memory.py` 的日常自包含入口以 `daily_only=True` 运行，只暴露 `{rule,doctor}`，不暴露 `setup` 或 `sync`，且无需 `PYTHONPATH` 或 `site-packages`（通过 `python -B -S` 执行）。

已退役命令（v2.0 明确返回 `invalid_request`）：`proposal create/replace/confirm/discard`、`rule preview-bundle`、`rule deploy-bundle`、`maintenance core-cutover`。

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
- 只有派生 `rule_id`（`rule_<12-hex>`）与 `When / Do / Skip` 持久化到 `AGENTS.md` 的受管块 `<!-- agent-memory:confirmed-rules:start -->` ... `<!-- agent-memory:confirmed-rules:end -->` 中；`why` 与 `evidence` 永不写入 `AGENTS.md` 或 SQLite。
- 受管块外字节必须保持逐字节不变；单规则上限 `1,024 B`（UTF-8 LF），整块上限 `8,192 B`（目标物理换行）。

## 只读预览（`rule plan`）与人类可读输出

`rule plan` 零写操作、不打开 Store、不消耗授权，返回 `rule_plan_v2` 负载（兼容包含 `rule_preview_v1` 字段）：

- `status`: `"ready"` | `"noop"` | `"blocked"`
- `operation`: `"deploy"` | `"replace"` | `"consolidate"` | `"revoke"` | `"noop"`
- `instruction_target`, `target_path`, `target_before_sha256`, `target_after_sha256`
- `before_bytes`, `projected_bytes`, `budget_bytes` (`8192`), `capacity`（单条 + 整块明细）
- `budget_bar`: 人类可读进度条字符串（如 `[████████░░] 6,874 / 8,192 B (83.9%) -> 7,104 / 8,192 B (86.7%)`）
- `diff`: 标准 Unified Diff 文本（`--- a/AGENTS.md` / `+++ b/AGENTS.md`）
- `replaced_rules`: 被替换或撤销的原有规则明细（含完整 `id / trigger / action / skip_boundary`，用于合并/编辑时核对无条款遗漏）

## 授权锚点（Codex Ingress Hook）

- `UserPromptSubmit` 与 `SessionStart(source=compact)` 由内容寻址不可变 zipapp（`~/.codex/agent-memory-sidecar/runtime/agent-memory-<16hex>.pyz`）执行。
- Hook 仅记录有界事件元数据与 prompt SHA-256（不保存原始正文），输出的 `hookSpecificOutput.additionalContext` 固定为纯锚点：

```text
approval_ref=user_prompt:<event_id>
```

- 最大字节预算 `48 B`（典型 `41 B`），零自然语言指令、零被动发现提示词。
- 每次 `rule apply` / `rule revoke` 校验 `approval_ref` 属于当前会话最新未过期（7 天内）且同作用域的用户事件，并在文件原子落盘后于同一数据库事务中单次消费；重放、跨作用域或过期均在文件变更前拒绝（`approval_invalid` / `scope_mismatch`）。

## 全局双写与 L1 同步边界

- **全局规则写入 / 撤销（Codex L3）**：先验证 bound canonical source（`global/AGENTS.md`）与本机 `~/.codex/AGENTS.md` 完整字节一致，再在文件锁与 `transactions/` 崩溃恢复日志保护下同事务更新两个文件，使本机离线场景下的新增/撤销立即可用；返回 `publication_required: true`，提示另行完成私有 Git commit/push，再按需执行 `agent-memory sync`。
- **L1 四宿主同步（`agent-memory sync`）**：从 `origin/main` 隔离 clone 读取已发布提交；默认 `--dry-run` 返回 `plan_hash` 与各宿主动作；`--apply --plan-hash <hash>` 原子物化并逐宿主读回；Claude（`CLAUDE.md`）与 Antigravity（`config/rules/01-global-charter.md` + `02-confirmed-rules.md`，单文件 `<= 24,000 B`）均须显式接入，并支持精确退场 `--unenroll-claude` / `--unenroll-antigravity`。详见 [global-instruction-sync-v1.md](../../specs/global-instruction-sync-v1.md)。

## 未决事务预检与两跳升级边界

- `setup` 与 `doctor` 只读检查 Store 同级 `transactions/` 与 `~/.agents/agent-memory/instruction-sync-recovery.json`；存在未完成事务时一律 fail-closed（`pending_transaction_present`）并保留全部原文件，禁止静默清理。
- 遇到 pre-Core-v1（`v0.2.0` 之前）旧库时，`setup` / `doctor` 返回 `migration_required`，明确指引先经不可变历史版本 `v0.8.0` 完成 Core v1 切换后再升级 `v2.x`。

## 公开单源薄入口（`install.py`）

位于 `plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py`（`<=200` 行纯标准库）：

- `install.py resolve --output <new-dir> [--version vX.Y.Z]`：解析指定或最新稳定不可变 GitHub Release，核验非 Draft/非 Prerelease、`isImmutable=true`、tag/commit、`SHA256SUMS`、`release-manifest.json` 与资产 SHA-256 后输出 `agent_memory_release_resolution_v2 / verified`；失败返回 `release_resolution_blocked`，绝不回退浮动分支或本地猜路径。
- `install.py bootstrap [--version vX.Y.Z] [--apply] [--global-rules-source <dir>]`：经 `resolve` 校验后安装验证过的 Core wheel，按需调用 `setup [--apply]` 与 `doctor` 并返回实际读回。

## 关键错误码

| 错误码 | 含义 |
| --- | --- |
| `invalid_request` / `invalid_proposal` | 参数、命令或七字段负载不合法 |
| `approval_invalid` / `scope_mismatch` | `approval_ref` 缺失、过期、已消费或跨作用域 |
| `instruction_capacity_exceeded` | 单条超 `1,024 B` 或受管块超 `8,192 B` |
| `instruction_target_shadowed` | 存在非空 `AGENTS.override.md` 屏蔽目标 |
| `global_instruction_drift` | 规范源、绑定或本机目标失去字节一致 |
| `pending_transaction_present` | 检测到未完成规则或同步恢复日志，已保留原件并阻断 |
| `migration_required` | 检测到非 Core v1 旧库，须先经 `v0.8.0` 两跳升级 |
| `instruction_cleanup_required` | 写入与授权已提交，仅事务日志清理待重试（`operation_committed=true`） |
| `antigravity_rule_size_exceeded` | Antigravity 任一拆分规则文件超出 `24,000 B` |
| `release_resolution_blocked` | Release 不可变性、签名/校验和或清单核验未通过 |

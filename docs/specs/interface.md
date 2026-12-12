# Agent Memory L3 接口契约（v4.0）

- Status: active
- Owner layer: project_docs
- Applies when: 实现、测试或调用 CLI、规则格式、防膨胀审计、会话摘要、多宿主同步与安装自检接口。
- Avoid when: 只需高层原则或边界；先读 [L1 公理](axioms.md) 与 [L2 拓扑](topology.md)。
- Last verified: 2026-12-07
- Evidence: [Core contract](../../specs/agent-memory-core-v1.md)、[Global instruction sync v1](../../specs/global-instruction-sync-v1.md)、[Public distribution v1](../../specs/public-distribution-v1.md)、[ADR 0087](../decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)

## CLI 命令面

所有 JSON 输出沿用 `agent_memory_result_v1`（退出码 `0` 成功或幂等 noop，`1` 失败；`--format human` 输出紧凑终端文本）：

```text
agent-memory sync   [--dry-run | --apply] [--plan-hash <sha256>] [--from-local]
                    [--source <dir-or-url>] [--codex-home <dir>] [--pi-agent-dir <dir>]
                    [--claude-home <dir>] [--antigravity-home <dir>] [--state-dir <dir>]
                    [--adopt-existing HOST=SHA256]...
                    [--unenroll-claude | --unenroll-antigravity]
agent-memory instructions sync ...          # sync 兼容别名

agent-memory rule list   [--target project_agents|global_agents] [--target-file <path>] [--state-dir <dir>]
agent-memory rule plan   (--from-json <json-or-file-or--> | --id <slug> --when <t> --do <a> --skip <s> [--scope project|global]
                          | --revoke <rule_id>) [--supersedes <rule_id>]... [--target-file <path>] [--state-dir <dir>]
agent-memory rule apply  (--from-json <json-or-file-or--> | --id <slug> --when <t> --do <a> --skip <s> [--scope project|global])
                          [--yes | --plan-hash <sha256>] [--supersedes <rule_id>]... [--target-file <path>] [--state-dir <dir>]
agent-memory rule revoke <rule_id> [--yes | --plan-hash <sha256>] [--target-file <path>] [--state-dir <dir>]
agent-memory rule preview ...               # rule plan 兼容别名
agent-memory rule deploy  ...               # rule apply 兼容别名

agent-memory audit  [--target global_agents|project_agents|all] [--target-file <path>] [--state-dir <dir>]

agent-memory digest [--workspace <dir>] [--host all|codex|pi|claude|antigravity]
                    [--days <1..90>] [--limit <1..30>] [--state-dir <dir>]

agent-memory setup  [--apply] [--global-rules-source <dir>] [--rebind-global-rules-source]
                    [--prune-legacy-cache] [--state-dir <dir>]
agent-memory doctor [--state-dir <dir>]
```

安装在 `~/.agents/skills/lly-memory/scripts/agent-memory.py` 与 `~/.claude/skills/lly-memory/scripts/agent-memory.py` 的自包含入口支持 `python -B -S` 无外部 `PYTHONPATH` 执行。

## 规则语义短名与输入格式

- **主键规则**：新规则推荐使用可读语义短名（`^[a-z0-9][a-z0-9_-]{1,63}$`，如 `cleanup-refusal`）。对已有短名执行 `apply` 会在原地更新条款而**保持短名不变**，不拽断宪章引用。既有 `rule_<12hex>` 规则完全兼容读取、更新、合并与撤销。
- **输入方式**：
  1. 精简 CLI 参数：`--id <slug> --when <触发条件> --do <执行动作> --skip <跳过边界> [--scope project|global]`；
  2. 精简 JSON：`{"id": "...", "when": "...", "do": "...", "skip": "...", "scope": "project|global"}`（同时兼容旧七字段 `trigger`/`action`/`skip_boundary`/`instruction_target`，`why`/`evidence` 永不落盘）。
- **持久化边界**：仅写入受管块 `<!-- agent-memory:confirmed-rules:start -->` ... `<!-- agent-memory:confirmed-rules:end -->`；块外字节逐字节不变；单条上限 `1,024 B`（UTF-8 LF），受管块上限 `8,192 B`；命中密文模式直接拒绝（`secret_detected`）。

## 分区预览、低阻确认与多端同写

- `rule plan` 零写操作，返回 `rule_plan_v2` 负载（含 `status`, `operation`, `before_bytes`, `projected_bytes`, `budget_bytes`, `capacity`, `budget_bar`, `diff`, `replaced_rules`, `block_sha256`, `plan_hash`）。`plan_hash` 绑定受管块前后摘要而非整份文件摘要，因此修订宪章正文不会误拦规则计划。
- `rule apply` / `rule revoke` 在单排他锁内执行：传入 `--plan-hash <sha256>` 时严格核验受管块前后摘要一致；在用户明确确认 Diff 后可直接传 `--yes` 执行而无需抄写 64 位哈希（未传 `--yes` 且未传 `--plan-hash` 时拒绝写入，返回 `confirmation_required`）。
- 全局写入/撤销在单锁内同时原子更新 `editable_source_root/global/AGENTS.md` 与所有已接入本机宿主投影（Codex、Pi、Claude、Antigravity `01/02 <= 24,000 B`），若任一宿主存在外部手工漂移则阻断（`global_instruction_drift`）。

## 防膨胀审计（`agent-memory audit`）

纯只读巡检目标规则文件，输出：
- 宪章字节数、受管规则块字节数（`x / 8,192 B`）、总字节数及 Antigravity 双分片实测尺寸（单分片 `> 12,000 B` 软预警、`> 24,000 B` 超限阻断）；
- 宪章正文对规则 ID 的引用检查（报告悬空引用与可按需升级为语义短名的旧 `rule_<12hex>` 列表）；
- 规则健康提示：超 `700 B` 过长条目、与宪章或同块规则高重叠条目、疑似流程说明应下沉按需 Skill 的条目。

## 跨 Worktree 会话摘要（`agent-memory digest`）

纯只读扫描，先通过 `git rev-parse --git-common-dir` 与 `git worktree list` 聚合当前仓库全部 Worktree 路径，再按宿主采集：
- **Codex**：扫描 `~/.codex/sessions`，将 Worktree `cwd` 归并回主仓；
- **Pi**：先按工作区编码目录直滤 `~/.pi/agent/sessions`，再按时间取最近 `--limit` 条并沿最新叶节点 `parentId` 回溯活跃分支；
- **Claude Code**：先按工作区编码目录直滤 `~/.claude/projects`；
- **Antigravity**：优先读取 `instruction-sync.json` 中已登记宿主下的 `antigravity-acp/brain` 及本机 T3/CLI 脑目录，从同级只读 `conversation_summaries.db`（`workspace_uris`）或日志头信息权威匹配工作区（绝不从 `read_file`/`tool_calls` 路径猜测归属）、从 `transcript_full.jsonl` 提取 `<user_request>`、从 `PLANNER_RESPONSE.response` 提取结论；
- 统一剥离 `<t3_code_instructions>` 与技能引导模板噪音并脱敏凭据后输出；永不直连 T3 `statev2.sqlite`。

## 关键错误码

| 错误码 | 含义 |
| --- | --- |
| `invalid_request` / `invalid_proposal` | 参数、短名或规则负载不合法 |
| `confirmation_required` | `rule apply` / `rule revoke` 既未提供 `--yes` 也未提供 `--plan-hash` |
| `stale_plan` | 提供的 `--plan-hash` 与锁内重算结果不一致 |
| `secret_detected` | 规则文本命中密钥或凭证模式 |
| `instruction_capacity_exceeded` | 单条超 `1,024 B` 或受管块超 `8,192 B` |
| `instruction_target_shadowed` | 存在非空 `AGENTS.override.md` 屏蔽目标 |
| `global_binding_missing` / `global_instruction_drift` / `host_target_drift` | 未绑定全局源或目标文件存在未纳入管理的本地漂移 |
| `instruction_source_dirty` / `instruction_source_unpublished` | 本地规范仓存在未提交或未推送修改，阻断远端旧快照覆盖 |
| `antigravity_rule_size_exceeded` | Antigravity 任一拆分规则文件超出 `24,000 B` |
| `unsafe_target_path` | 目标路径为符号链接、重解析点或非普通文件 |

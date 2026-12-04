# Agent Memory v3.0 领域词汇

- Status: active
- Owner layer: project_docs
- Applies when: 命名 Agent Memory 的规则、六态路由、锁内校验、同步与证据。
- Avoid when: 只需执行普通项目工作。
- Last verified: 2026-12-04
- Evidence: [L1](docs/specs/axioms.md)、[L2](docs/specs/topology.md)、[L3](docs/specs/interface.md)、[ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)、[ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md)

## 规则与行为权威

- `confirmed_rule`：用户明确确认、通过七字段校验并持久化为 `When / Do / Skip` 的协作规则。
- `rule_id`：由 `(instruction_target, trigger, action, skip_boundary)` 确定性派生的 `rule_<12-hex>` 标识。
- `instruction_target`：原生行为 owner，只允许 `project_agents` 或 `global_agents`。
- `managed_instruction_block`：`AGENTS.md` 中由 `<!-- agent-memory:confirmed-rules:start/end -->` 包裹的有界规则区块（上限 `8,192 B`）；区块外字节归用户。
- `rule_plan_v2`：`rule plan` 的只读预演输出，包含标准 Unified Diff、容量测量、`budget_bar`、`replaced_rules` 与确定性 `plan_hash`。
- `six_outcome_routing`：会话经验沉淀的六态归属分流（`already_covered`、`no_persistent_owner`、确定性门禁脚本、当前项目 `AGENTS.md`·ADR、按需个人技能、全局受管规则块）。
- `publication_required`：全局规则已完成本机可编辑源与已接入四宿主投影原子同写，但私有 Git 尚需 commit/push 以供他机同步。

## 排他锁与最小状态

- `plan_hash`：绑定目标路径、操作、前像/后像 SHA-256 与提案摘要的确定性校验值；`rule apply / revoke` 与 `sync --apply` 均在 `lock_paths()` 排他锁内重验。
- `editable_source_root`：`instruction-sync.json` 中记录的本机可编辑规范 Git 签出目录，与远端只读同步快照 `source_root` 解耦，消除双源脑裂。
- `physical_target_containment`：拒绝用户或仓库可控的 symlink、Windows reparse point、非普通文件与多硬链接；不误拒 POSIX OS 顶层目录映射（如 `/var -> /private/var`）。

## 多宿主同构分发

- `lly-memory`：四宿主共享的按需技能（`~/.agents/skills/lly-memory` + `~/.claude/skills/lly-memory`），承载项目全景速览、跨端会话复盘分流与规则演进，平时 0 字节常驻负担。
- `session_digest`：`agent-memory digest --workspace <dir>` 输出的工作区有界、凭据脱敏的本机四端会话摘要（Pi 支持活跃 `/tree` 分支过滤，T3 配合原生 MCP）。
- `global_instruction_sync_v2`：四宿主全局规范同步与绑定状态契约（Codex / Pi `AGENTS.md`、Claude `CLAUDE.md`、Antigravity `01/02` 双文件 `<=24,000 B` 切分及双文件组合摘要）。

## 状态与证据

- `生效中`：实际目标 `AGENTS.md` 中可解析且未被非空 `AGENTS.override.md` 屏蔽的规则。
- `已停用`：刚撤销或被 `AGENTS.override.md` 屏蔽的规则。
- `configured_readiness` / `instruction_deployed` / `model_adoption_observed` / `continuity_observed` / `product_effect_observed`：逐级独立的证据层，低层不代签高层。

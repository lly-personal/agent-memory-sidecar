# Agent Memory v2.0 领域词汇

- Status: active
- Owner layer: project_docs
- Applies when: 命名 Agent Memory 的规则、授权、同步、状态与证据。
- Avoid when: 只需执行普通项目工作。
- Last verified: 2026-12-04
- Evidence: [L1](docs/specs/axioms.md)、[L2](docs/specs/topology.md)、[L3](docs/specs/interface.md)、[ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)

## 规则与行为权威

- `confirmed_rule`：用户明确授权、通过七字段校验并持久化为 `When / Do / Skip` 的协作规则。
- `rule_id`：由 `(instruction_target, trigger, action, skip_boundary)` 确定性派生的 `rule_<12-hex>` 标识。
- `instruction_target`：原生行为 owner，只允许 `project_agents` 或 `global_agents`。
- `managed_instruction_block`：`AGENTS.md` 中由 `<!-- agent-memory:confirmed-rules:start/end -->` 包裹的有界规则区块（上限 `8,192 B`）；区块外字节归用户。
- `rule_plan_v2`：`rule plan` 的只读预演输出，包含标准 Unified Diff、容量测量、人类可读预算条与被替换条款清单。
- `publication_required`：全局规则已完成源与本机目标双写，但私有 Git 尚需 commit/push；它不代表本机未生效。

## 授权与运行时

- `approval_ref`：Codex Hook 随当前用户消息输出的 `<=48 B` 纯锚点（`approval_ref=user_prompt:<event_id>`），用于一次确定性授权消费。
- `immutable_runtime`：LF 规范化、内容寻址的 zipapp（`agent-memory-<16hex>.pyz`），仅供 Codex Hook 调用。
- `Core Store`：保留 Core v1 七表结构的私有 SQLite（`memory.sqlite`），实现现有工作站零迁移升级，不保存规则或 prompt 正文。
- `physical_target_containment`：拒绝用户或仓库可控的 symlink、Windows reparse point、非普通文件与多硬链接；不误拒 POSIX OS 顶层目录映射（如 `/var -> /private/var`）。

## 多宿主同步与分发

- `global_instruction_sync_v1`：`agent-memory sync` 的四宿主全文档分发契约（Codex / Pi `AGENTS.md`、Claude `CLAUDE.md`、Antigravity `01/02` 双文件 `<=24,000 B` 切分）。
- `global_instruction_binding`：本机保存的规范源路径、commit 与完整文件 hash 元数据，用于漂移校验。
- `thin_bootstrap_anchor`：唯一单源冷启动入口（`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/`），仅验证不可变 Release 后安装 Core 或执行同步。

## 状态与证据

- `生效中`：实际目标 `AGENTS.md` 中可解析且未被非空 `AGENTS.override.md` 屏蔽的规则。
- `已停用`：刚撤销或被 `AGENTS.override.md` 屏蔽的规则。
- `configured_readiness` / `native_ingress` / `transport_observed` / `instruction_deployed` / `model_adoption_observed` / `continuity_observed` / `product_effect_observed`：逐级独立的证据层，低层不代签高层。

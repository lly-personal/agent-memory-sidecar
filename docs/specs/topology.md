# Agent Memory L2 系统拓扑（v2.0）

- Status: active
- Owner layer: project_docs
- Applies when: 判断组件职责、数据流、持久化、多宿主边界或公开分发拓扑。
- Avoid when: 只需查具体命令、字段或错误码；直接读 [L3 接口规范](interface.md)。
- Last verified: 2026-12-04
- Evidence: [L1 公理](axioms.md)、[Core v1 ADR](../decisions/0057-agent-memory-core-v1.zh.md)、[Runtime storage policy ADR](../decisions/0058-persistent-runtime-journal.zh.md)、[有界规则集演化 ADR](../decisions/0059-bounded-behavior-set-evolution.zh.md)、[多宿主三阶能力阶梯 ADR](../decisions/0083-multihost-capability-ladder.zh.md)、[v2.0 架构消融与收敛 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)

## 核心拓扑

```mermaid
flowchart LR
    U["用户显式请求（记住 / 编辑 / 撤销 / 同步）"] --> A["Agent + $CODEX_HOME/skills/agent-memory"]
    H["Codex Hook：<=48 B approval_ref 锚点"] --> R["Runtime Ledger（7 表 Core v1 Store）"]
    A --> P["rule plan：只读 Unified Diff + 8 KiB 预算"]
    A --> C["Rule Service：作用域 / 单次授权 / 原子文件事务"]
    R --> C
    C --> PA["项目 AGENTS.md"]
    C --> GS["Global Git source（global/AGENTS.md）"]
    C --> GA["本机 ~/.codex/AGENTS.md"]
    GS -.->|"agent-memory sync"| S["L1 四宿主同步"]
    S --> COD["Codex AGENTS.md"]
    S --> PI["Pi AGENTS.md"]
    S --> CL["Claude CLAUDE.md（显式接入）"]
    S --> AG["Antigravity 01/02 rules（<=24 KB 切分）"]
```

## 单一所有权

| 组件 | 唯一职责 | 不负责 |
| --- | --- | --- |
| 用户 | 显式发起记住、修改、撤销或同步；审查差异与范围；决定长期规则取舍 | 维护数据库、哈希或同步元数据 |
| Codex Skill（`$CODEX_HOME/skills/agent-memory`） | 仅在用户显式请求规则操作时调用自包含 `-B -S` 入口，展示 Unified Diff 与预算并读回结果 | 被动后台发现、跨宿主安装、模板化话术或第二行为权威 |
| Hooks（Codex-only） | `UserPromptSubmit` 记录有界事件 hash 并输出 `<=48 B` `approval_ref`；`SessionStart(compact)` 只读重传 | 注入行为提示词、分类意图、审批规则或保存正文 |
| Runtime / Authorization Ledger | 7 天有界事件窗口与 `approval_consumptions` 单次消费防重放 | 保存规则正文、prompt 原文或候选提案库 |
| Rule Service + `rule_journal` | 作用域/漂移/预算校验、项目单写与全局双写原子事务及崩溃恢复 | 语义去重、自动 Git push |
| `instruction_sync`（L1） | 从已发布 `origin/main` 隔离读取完整 `global/AGENTS.md` 并向已接入四宿主物化与回读 | 安装 Hook、写入非 Codex L3 规则、拉取活跃工作区 |
| `codex_integration` + `runtime_package` | 构建 LF 规范化内容寻址 zipapp、写 `hooks.json`、安装 Windows ACL 安全 Skill、只读预检未决事务与 `doctor` | 静默迁移 pre-Core-v1 旧库或覆盖未决事务 |
| 单源薄入口（`plugins/.../agent-memory-bootstrap-anchor`） | 验证不可变 GitHub Release（tag/commit/`SHA256SUMS`/manifest）并执行公开冷启动安装或同步 | 复制 Core 实现、多机重型观测、携带私有 Owner |

## 多宿主能力阶梯（v2.0）

| 阶梯 | 能力 | Codex | Pi | Claude Code | Antigravity |
| --- | --- | --- | --- | --- | --- |
| **L1** | 全局规范同步（`agent-memory sync`） | 支持（`AGENTS.md`） | 支持（`AGENTS.md`） | 支持（显式接入 `CLAUDE.md`） | 支持（显式接入双文件 `config/rules/01-global-charter.md` + `02-confirmed-rules.md`，单文件 `<=24,000 B`） |
| **L3** | 规则审批与受控写入（`rule list/plan/apply/revoke`） | **支持（唯一 L3 写入口）** | 阻断（待 ADR） | 阻断（待 ADR） | 阻断（待 ADR） |

> 原 L2 `global-owner-scout` 已在 v2.0 退役（[ADR 0085](../decisions/0085-v2-ablation-and-core-convergence.zh.md)），项目理解与复盘由通用工程/产品审查工具承担，不绑定在 Sidecar 内。

## Store 与零迁移兼容

v2.0 保持既定 Core v1 七表 SQLite Schema（`CORE_SCHEMA_SHA256` 不变）：`core_schema`、`prompt_events`、`runtime_sessions`、`proposal_tokens`（保留空表以零迁移兼容，v2.0 不再写入）、`approval_consumptions`、`runtime_installation`、`global_instruction_binding`。

- 现有 `v0.5–v0.8` 工作站升级至 `v2.0` 无需迁移数据库，原有 `global_instruction_binding` 与事件记录平滑保留。
- 仍处于 pre-Core-v1（`v0.2.0` 之前）的旧库触发 fail-closed `migration_required`，须先经不可变版本 `v0.8.0` 完成两跳切换。
- 短期文件事务日志位于 Store 同级 `transactions/` 目录，同步恢复标记位于 `~/.agents/agent-memory/instruction-sync-recovery.json`；`setup` 与 `doctor` 先只读检测，遇未决事务一律阻断并保留原件。
- 短生命周期 Hook 连接（`CoreDatabase(runtime=True)`）维持 `journal_mode=PERSIST`、`synchronous=NORMAL`（[ADR 0058](../decisions/0058-persistent-runtime-journal.zh.md)）；`rule list` 使用严格只读 URI `?mode=ro`，在受限沙盒无权访问私有 Store 时退回直接读取权威 `AGENTS.md`。

## 数据流

### 1. 显式规则变更（Codex L3）

```text
用户显式说“记住 / 修改 / 撤销 …”
-> Codex Hook 产生 <=48 B approval_ref=user_prompt:<event_id>
-> Agent 运行 `rule list` 与 `rule plan`（只读 Unified Diff + x / 8,192 B 预算条）
-> 若无歧义，运行 `rule apply` 或 `rule revoke`（--approval-ref）
   若存在歧义或合并需确认，先展示 Unified Diff 等用户回复后再以新 approval_ref 执行
-> 单目标（项目）或双目标（全局源 + 本机 target）原子事务落盘 + 消费单次授权
-> 读回真实 target；全局变更独立完成 Git commit/push 并分开汇报本机生效与远端发布
```

### 2. 四宿主全局同步（L1）

```text
agent-memory sync --dry-run
-> 校验 clean canonical source (origin/main) -> 隔离 clone 读取 committed global/AGENTS.md
-> 校验各宿主漂移 / override / Antigravity 24 KB 切分 -> 返回 plan_hash 与差异摘要
-> 确认后执行 agent-memory sync --apply --plan-hash <hash>
-> 原子写各宿主文件与各自 Registry 绑定 + 逐宿主读回 -> 汇报本机物化与 reload_required
```

## 公开分发拓扑

1. `pyproject.toml` 构建纯 Core wheel 与 sdist（可复现构建、LF 规范化、不含测试/脚本/插件）。
2. `agent-memory-portable-<version>.zip` 打包 Core wheel/sdist、单源薄入口插件（`plugins/agent-memory-sidecar/`）、原生宿主清单（`.agents/plugins/marketplace.json`、`.claude-plugin/marketplace.json`、`package.json`）、现行规范、`COMPATIBILITY.md`、`LICENSE` 与 commit-bound `source-manifest.json`。
3. Tag CI 生成并校验带 provenance attestation 的 Draft Release；唯一发布边 `scripts/publish_release.py`（`download-draft` -> `inspect` -> `apply`）核验 `plan_hash` 与不可变读回后转正。详见 [public-distribution-v1.md](../../specs/public-distribution-v1.md) 与 [release-promotion-v1.md](../../specs/release-promotion-v1.md)。

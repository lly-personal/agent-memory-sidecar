# Agent Memory L2 系统拓扑（v3.0）

- Status: active
- Owner layer: project_docs
- Applies when: 判断组件职责、数据流、最小状态文件、四宿主同构边界或公开分发拓扑。
- Avoid when: 只需查具体命令、字段或错误码；直接读 [L3 接口规范](interface.md)。
- Last verified: 2026-12-04
- Evidence: [L1 公理](axioms.md)、[有界规则集演化 ADR](../decisions/0059-bounded-behavior-set-evolution.zh.md)、[v2.0 架构消融与收敛 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)、[v3.0 同权限状态机消融与四宿主同构收敛 ADR](../decisions/0086-v3-four-host-isomorphic-convergence.zh.md)

## 核心拓扑

```mermaid
flowchart LR
    U["用户显式请求（复盘 / 记住 / 归并 / 撤销 / 同步）"] --> M["四端共享按需技能 lly-memory"]
    M --> D["agent-memory digest + T3 原生线程 MCP（工作区有界只读复盘）"]
    D --> R6["六态归属分流 -> 原 Owner（脚本 / 项目规范 / 个人技能 / 全局规则）"]
    M --> P["rule plan：只读 Unified Diff + 8 KiB 水位 + plan_hash"]
    P --> C["用户明确确认（T3 原生确认卡 / 当前会话回复）"]
    C --> W["Rule Service：lock_paths 排他锁 + 前像校验 + 崩溃恢复日志"]
    W --> PA["项目 AGENTS.md"]
    W --> GS["本机可编辑源 global/AGENTS.md"]
    W --> H4["本机已接入四宿主投影（Codex / Pi / Claude / Antigravity 01+02）"]
    GS -.->|"Git push + 他机 agent-memory sync"| H4
```

## 单一所有权

| 组件 | 唯一职责 | 不负责 |
| --- | --- | --- |
| 用户 | 显式发起复盘、记住、修改、撤销或同步；审查六态分流与 Unified Diff 并拍板 | 维护哈希、锁或同步元数据 |
| 共享技能 `lly-memory`（`~/.agents/skills/lly-memory` + `~/.claude/skills/lly-memory`） | 按需引导 `Inspect`（项目速览）、`Retro`（跨端复盘与六态分流）与 `Rule & Sync`（差异预演与确认落盘） | 常驻消耗上下文、后台被动扫描或充当第二行为权威 |
| `session_digest`（`agent-memory digest`） | 只读提取目标 `--workspace` 下 Codex、Pi（活跃 `parentId` 分支）、Claude 与 Antigravity 会话摘要并脱敏凭据 | 跨工作区抓取无关工程、直连锁死 T3 `statev2.sqlite` 或持久化对话副本 |
| `RuleService` + `FileTransactionCoordinator` | 在 `lock_paths()` 排他锁内重验 `plan_hash`、容量预算与多端一致性，通过恢复日志执行原子单写/多写 | 维护 SQLite 事件库、自动 Git push 或静默合并冲突 |
| `instruction_sync`（`agent-memory sync`） | 隔离读取已发布 `origin/main` 的 `global/AGENTS.md`，在保护未发布本地修改的前提下物化到四宿主 | 覆盖 `editable_source_root` 未提交/未推送修改、安装宿主 Hook |
| `setup` / `doctor`（`codex_integration`） | 安装 ACL 安全的双根 `lly-memory` 技能与 `source.json` 回执，零丢失迁移旧版四端 SQLite 绑定并清退旧 Hook/副本 | 触碰无关用户自定义钩子或静默删除含未发布规则的旧快照 |
| 单源薄入口（`plugins/.../agent-memory-bootstrap-anchor`） | 新机冷启动时校验不可变 GitHub Release（tag/commit/`SHA256SUMS`/manifest）并安装 Core wheel | 日常会话驻留或复制 Core 实现 |

## 四宿主同构能力矩阵（v3.0）

| 能力面 | Codex | Pi | Claude Code | Antigravity / T3 |
| --- | --- | --- | --- | --- |
| **全局规范投影** | `~/.codex/AGENTS.md` | `~/.pi/agent/AGENTS.md` | 显式接入 `~/.claude/CLAUDE.md` | 显式接入 `config/rules/01-global-charter.md` + `02-confirmed-rules.md`（单文件 `<= 24,000 B`） |
| **技能投影路径** | `~/.agents/skills/lly-memory` | `~/.agents/skills/lly-memory` | `~/.claude/skills/lly-memory` | `~/.agents/skills/lly-memory`（经 `skills.json` 共享根加载） |
| **会话复盘入口** | `agent-memory digest` | `agent-memory digest`（活跃 `/tree` 分支） | `agent-memory digest` | 原生 `t3_thread_*` MCP + `agent-memory digest` |
| **规则演进与撤销** | `rule list/plan/apply/revoke` | `rule list/plan/apply/revoke` | `rule list/plan/apply/revoke` | `rule list/plan/apply/revoke` |

## 无 SQLite 状态与平滑升级

v3.0 彻底移除 7 表 SQLite `memory.sqlite` 与 `.pyz` 运行时，仅保留纯 JSON 状态文件 `~/.agents/agent-memory/instruction-sync.json`（`global_instruction_sync_v2`）：

- 记录 `source_identity`、`editable_source_root`（本机可编辑规范 Git 仓）、`source_root`（最近远端同步快照）、`source_commit`、`source_file_sha256`、`targets`（已接入宿主目录）与 `bindings`（各宿主 `source_file_sha256` 与 `target_file_sha256`，含 Antigravity 双文件组合摘要）。
- 从 `v2.0` / `v0.5–v0.8` 升级时，`instruction_sync` 与 `setup --apply` 自动只读读取各已接入宿主旧 `memory.sqlite` 中的 `global_instruction_binding`，验证无未完成事务且无未入源规则后平滑迁入 `instruction-sync.json` 并清理旧库。
- 遇到更早的 pre-Core-v1（`v0.2.0` 之前）旧库仍返回 `migration_required`，指引经不可变历史版本 `v0.8.0` 过渡。
- 短期文件恢复日志位于 `~/.agents/agent-memory/transactions/` 与 `instruction-sync-recovery.json`；`setup` 与 `doctor` 只读预检，遇未决日志一律 fail-closed（`pending_transaction_present`）。

## 公开分发拓扑

1. `pyproject.toml` 构建纯标准库 Core wheel 与 sdist（可复现构建、LF 规范化）。
2. `agent-memory-portable-<version>.zip` 打包 Core wheel/sdist、`skills/lly-memory/`、冷启动单源薄入口（`plugins/agent-memory-sidecar/`）、原生冷启动清单、现行规范、`COMPATIBILITY.md`、`LICENSE` 与 commit-bound `source-manifest.json`。
3. Tag CI 生成带 provenance attestation 的 Draft Release；唯一发布边 `scripts/publish_release.py` 核验 `plan_hash` 与不可变读回后转正。

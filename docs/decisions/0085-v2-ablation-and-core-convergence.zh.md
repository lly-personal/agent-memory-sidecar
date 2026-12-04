# ADR 0085: v2.0 架构消融、L1 同步升格与 L3 体验收敛

- Status: accepted
- Date: 2026-12-04
- Supersedes: ADR 0060 / 0063 / 0064 / 0065 / 0066 / 0067 / 0068 / 0070 / 0071 / 0075 / 0076 / 0078 / 0079 / 0080 中关于 Global Owner Scout、Workstation Bootstrap / Reconcile / Deployment Pack、32 位 `selection_token` 规则包与双副本 Anchor 的活跃契约；更新 ADR 0057 / 0069 / 0072 / 0081 / 0082 / 0083 / 0084 的 v2.0 边界
- Historical rollback & two-hop upgrade anchor: `v0.8.0`（保留最后包含 Scout、Workstation Bootstrap、Engineering Contract Review 与 pre-Core-v1 `core-cutover` 迁移器的不可变发行物）

## 背景与改变判断的事实

1. **工程体积与真实消费严重倒挂**：`v0.8.0` 非测试资产达 29,491 行，其中 `global-owner-scout`（~8.7k 行）、`agent-memory-workstation-bootstrap`（~5.2k 行）、`deploy_multihost.py`（926 行）、`core_cutover.py`（921 行）、双份 `resolve_release.py`（976 行）与 `engineering-contract-review`（294 行）占比超 60%，并占用 5 个宿主技能槽位；但日常持续跨宿主生效的只有 **L1 四宿主全局指令同步**，Core L3 三条主旅程连续 24 个版本处于 `UNVERIFIED_SINCE v0.5.4`，Scout L2 处于 `REJECTED`。
2. **Gate-0 实证结果（`codex-cli 0.174.0`）**：在真实工作站观测 `codex doctor` 证实 `approval policy = Never`、`filesystem sandbox = unrestricted`、`hooks = stable`；在隔离执行中观测现有 `UserPromptSubmit` Hook 真实触发并向模型注入 380+ B 的 `AMBIENT_V4` 隐藏提示词（导致模型对无关提示触发隐私拒绝），而仅靠 `PreToolUse` / 终端 TTY `[y/N]` 既无法抵御 `approval=Never` 或 Agent `write_stdin`，又会在无控制台子进程下挂起。
3. **保留的六项核心工程护栏**：在彻底消融 Scout、重型 Bootstrap、32 位确认码与每轮发现提示词的同时，保持六项已验证安全与一致性边界不动——不以可被 Agent 代答或无控制台挂起的 TTY 替代 Codex `UserPromptSubmit` 锚点；维持 v2.0 L3 Codex-only 冻结边界；保留兼容 Core v1 七表 SQLite 并增加脏事务只读预检；保持全局规则源与本机目标双写即时生效；保留 Codex 技能 `$CODEX_HOME/skills/agent-memory` 隔离与 `os.mkdir()` Windows 继承 ACL；保留 `8,192 B` 受管块行为反膨胀预算。

## 决策（用户批准 A1 + B1）

1. **A1 · 公开单源薄入口，彻底消融重型周边子系统**：
   - 整体退役并删除 `skills/global-owner-scout/`、`skills/agent-memory-workstation-bootstrap/`、`plugins/agent-memory-sidecar/skills/engineering-contract-review/`、`scripts/deploy_multihost.py`、`src/agent_memory_sidecar/core_cutover.py` 与重复副本 `.agents/skills/agent-memory-bootstrap-anchor/`。
   - 保留**唯一单源薄入口** `plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/`（内含 `<=200` 行纯标准库 `scripts/install.py`，验证不可变 GitHub Release、tag/commit、`SHA256SUMS` 与 `release-manifest.json` 后安装 Core wheel 或调用 `setup` / `sync`），配合 Codex / Claude Code / Pi 原生清单保持公开仓自洽；日常多机运维归属各自工作站维护工具。
   - 仍处于 pre-Core-v1（`< v0.3.0`）旧数据库的离线设备，先经不可变历史版本 `v0.8.0` 完成 Core v1 切换，再升级至 `v2.x`；`v2.0` 遇到非 Core v1 schema 时 fail-closed 报错并指向该两跳路径。
2. **B1 · 退役被动隐式发现与每轮提示词污染，瘦身 Codex Ingress 锚点**：
   - 退役实验性被动 `AMBIENT_V4` 每轮发现提示词（原 380+ B / 上限 512 B）、`proposal create/replace/confirm/discard` 命令仪式，以及 Scout `rule_revision_bundle_v2` / 32 位 `selection_token` 整包确认码体系。
   - Codex `UserPromptSubmit` 与 `SessionStart(source=compact)` Hook 仅输出 `<=48 B` 纯不透明锚点 `approval_ref=user_prompt:{event_id}`（零行为指令、零每轮注意力污染），维持单次消费、作用域绑定与防重放语义。
   - 保持现有 Core v1 七表 SQLite Schema（`CORE_SCHEMA_SHA256` 不变）以实现现有 Windows / macOS 工作站零迁移无损升级，并在 `setup` 与 `doctor` 中增加对 `transactions/` 与 `instruction-sync-recovery.json` 未决事务的只读 fail-closed 预检。
3. **L1 同步升格与 L3 人类可读体验收敛**：
   - 将 L1 四宿主同步升格为顶层一等命令 `agent-memory sync [--dry-run | --apply]`（同时保留 `agent-memory instructions sync` 兼容别名），统一去重 Claude / Antigravity 退场实现并保留全部 `dir_fd` / 回滚 / 24 KB 切分不变量。
   - 将 L3 规则命令收敛为 `agent-memory rule list | plan | apply | revoke`（保留 `rule deploy` / `rule preview` 兼容别名），`rule plan` 直接生成人类可读的 **Unified Diff**、`x / 8,192 B` 预算条及编辑/合并时的逐条原条款对照（新增与撤销均支持只读 `plan`），并支持 `--format json|human`。
   - 精简 `$CODEX_HOME/skills/agent-memory/SKILL.md`，删除 13 句模板化中文终态话术与被动发现指令，仅在用户显式要求记住、查看、修改或撤销规则时介入；保留 `os.mkdir()` 继承 Windows `CodexSandboxUsers` ACL 与 `-B -S` 无源码自包含执行能力。
4. **工程放行与自然采用解耦**：
   - 减负重构发布由自动化不变量测试、Windows/POSIX 安全与 ACL 回归、沙盒隔离实测及跨家族独立盲审放行；`COMPATIBILITY.md` 的 `VERIFIED_NATURAL` 行仍只由真实日常使用更新，不以工程验收或人工演练替代自然采用。

## 边界与不变量

- `AGENTS.md` 仍是唯一必须生效的行为权威；受管区 `8,192 B` 行为预算与 Antigravity `24,000 B` 单文件物理上限保持分离。
- v2.0 的 L3 写入严格限定 **Codex-only**；Pi、Claude Code 与 Antigravity 仅享 L1 同步，遵守 ADR 0083 的 L3 宿主确认门槛。
- 全局规则写入/撤销仍保持 canonical Git source 与本机 `~/.codex/AGENTS.md` 同事务双写（离线撤销本机立即生效），`git push` 与他机同步继续独立汇报。

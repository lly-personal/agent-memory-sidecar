# Agent Memory 用户指南（v2.0）

- Status: active
- Owner layer: project_docs
- Last verified: 2026-12-04
- Evidence: [L3 接口规范](specs/interface.md)、[Global instruction sync v1](../specs/global-instruction-sync-v1.md)、[ADR 0083](decisions/0083-multihost-capability-ladder.zh.md)、[ADR 0085](decisions/0085-v2-ablation-and-core-convergence.zh.md)

## 一句话定位与四宿主边界

Agent Memory v2.0 只做两件事：**四宿主全局 `AGENTS.md` 按需同步（L1）** + **Codex 有界协作规则读写与撤销（L3）**。

| 宿主 | L1 全局规范同步（`agent-memory sync`） | L3 规则读写与撤销（`agent-memory rule`） |
|---|---|---|
| **Codex** | 支持（`~/.codex/AGENTS.md`） | **支持（唯一 L3 规则写入口）** |
| **Pi** | 支持（`~/.pi/agent/AGENTS.md`） | 不支持（待宿主原生确认 ADR） |
| **Claude Code** | 支持（显式接入 `~/.claude/CLAUDE.md`） | 不支持（待宿主原生确认 ADR） |
| **Antigravity** | 支持（显式接入 `config/rules/01-global-charter.md` + `02-confirmed-rules.md`，单文件 `<= 24,000 B`） | 不支持（待宿主原生确认 ADR） |

> **Antigravity `/learn` 边界**：Antigravity 原生 `` `/learn` `` 仅用于项目本地工作区规则，不要用它修改由 L1 同步管理的全局 `01/02` 规则文件；否则会触发 `global_instruction_drift` 阻断。

## 日常怎么用（触发方式、代理动作与结果）

### 1. 同步四宿主全局规范（L1）

- **何时用**：您更新并推送了私有规范源 `global/AGENTS.md` 后，或要在另一台机器同步本机宿主规范时。若本机随后需要通过 Codex L3 直接向本地私有规范仓库提交全局规则修改，请用 `agent-memory setup --apply --global-rules-source <本地规范仓库> --rebind-global-rules-source` 显式绑定该本地可编辑签出。
- **怎么做**：
  ```powershell
  agent-memory sync --dry-run
  agent-memory sync --apply --plan-hash <preview-plan-hash>
  ```
  首次接入新宿主时显式传入 `--source <canonical-repo>` 及对应目录（`--codex-home` / `--pi-agent-dir` / `--claude-home` / `--antigravity-home`）。如需退场 Claude 或 Antigravity，先用 `--unenroll-claude` / `--unenroll-antigravity` 预览，再带 `--apply --plan-hash` 精确卸载。
- **你会收到什么**：预览展示源码 commit、目标宿主清单与 `plan_hash`；应用后逐宿主读回校验，并明确提示需刷新会话生效，同时标注他机与模型采用尚未验证。

### 2. 记住、查看、修改或撤销协作规则（Codex L3）

- **何时用**：普通开发保持完全安静，不再每轮弹窗或注入发现提示。当您明确想固化一条长期协作约束时，直接说：
  - 「记住一条本项目/跨项目规则：……」
  - 「查看当前生效的协作规则」
  - 「把 `rule_...` 修改为……」或「合并 `rule_a` 和 `rule_b`」
  - 「撤销 `rule_...`」
- **代理怎么处理**：
  1. 先运行只读 `agent-memory rule list` 与 `agent-memory rule plan` 生成 **Unified Diff**、`x / 8,192 B` 受管块预算条，以及编辑/合并时的逐条原条款对照。
  2. 如果您的请求无歧义，代理直接用当前消息的授权锚点完成写入或撤销并读回目标文件；如果范围、边界或合并取舍有歧义，代理先展示 Unified Diff，等您确认后再写。
  3. 项目规则写入当前主目录 `AGENTS.md`；跨项目规则同事务更新绑定规范源与本机 `~/.codex/AGENTS.md`（离线本机立即生效），随后再执行普通 Git 推送并分开汇报本机生效与跨机发布。
- **预算与边界**：单条规则上限 `1,024 B`，受管块上限 `8,192 B`。超限时只读预演直接阻断，不静默裁词、不自动删旧规则，也不降级为可选笔记。

### 3. 安装与自检

```powershell
# 校验并安装最新稳定不可变 Release（公开单源薄入口；Pi/Claude/Antigravity 仅需 L1 时追加 --l1-only）
python -B plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py bootstrap --apply

# 或从已验证 Release wheel 安装
python -m pip install .\agent_memory_sidecar-2.0.0-py3-none-any.whl
python -B -m agent_memory_sidecar setup --apply
python -B -m agent_memory_sidecar doctor
```

- 现有 `v0.5–v0.8` 工作站升级 `v2.0` 无需迁移数据库；若本机存在未完成的文件事务（`transactions/` 或 `instruction-sync-recovery.json`），`setup` 与 `doctor` 会原地保留并阻断。
- 若遇到更早的 pre-Core-v1（`< v0.3.0`）旧数据库，请先经不可变历史版本 `v0.8.0` 完成切换后再升级 `v2.0`。
- 历史功能提醒：项目理解/复盘（原 Scout）与通用工程评审（原 Engineering Contract Review）已在 v2.0 退役，不再占用技能槽位。

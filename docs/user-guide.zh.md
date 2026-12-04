# Agent Memory 用户指南（v3.0）

- Status: active
- Owner layer: project_docs
- Last verified: 2026-12-04
- Evidence: [L3 接口规范](specs/interface.md)、[Global instruction sync v1](../specs/global-instruction-sync-v1.md)、[ADR 0086](decisions/0086-v3-four-host-isomorphic-convergence.zh.md)

## 一句话定位与四宿主同构边界

Agent Memory v3.0 让 **Codex、Antigravity / T3、Pi、Claude Code** 四个工具共享同一个按需轻量入口 **`$lly-memory`**（日常 0 字节常驻、0 毫秒每轮损耗），聚焦三件事：

1. **按需复盘与六态归属分流（Retro & Inspect）**：复盘当前项目跨端真实会话或梳理陌生仓库全景，把有效经验与已证伪反模式精准路由回原 Owner，绝不无脑堆进全局规范。
2. **受控演进与随时撤销协作规则（Rule）**：先输出可读 Unified Diff、`x / 8,192 B` 水位条与被替换条款，经您明确确认后持排他文件锁落盘（全局规则一次确认同步写入本机规范仓与本机全部已接入宿主）。
3. **跨设备全局规范同步（Sync）**：从已发布的规范源 `origin/main` 向另一台工作站四端安全同步，并严守 Antigravity 单文件 `<= 24,000 B` 切分红线。

| 宿主 | 技能唤起入口 | 全局规范投影 | 会话复盘方式 | 规则读写与撤销 |
|---|---|---|---|---|
| **Codex** | `$lly-memory`（`~/.agents/skills/lly-memory`） | `~/.codex/AGENTS.md` | `agent-memory digest` | 支持（持锁 `plan_hash`） |
| **Antigravity · T3** | `$lly-memory`（`~/.agents/skills/lly-memory`） | `config/rules/01-global-charter.md` + `02-confirmed-rules.md`（各 `<= 24 KB`） | 原生 `t3_thread_*` MCP + `digest` | 支持（持锁 `plan_hash` + `24 KB` 预检） |
| **Pi** | `/skill:lly-memory` 或显式点名 | `~/.pi/agent/AGENTS.md` | `agent-memory digest`（沿活跃 `/tree` 分支） | 支持（持锁 `plan_hash`） |
| **Claude Code** | `/lly-memory`（`~/.claude/skills/lly-memory`） | 显式接入 `~/.claude/CLAUDE.md` | `agent-memory digest` | 支持（持锁 `plan_hash`） |

> **Antigravity `/learn` 边界**：Antigravity 原生 `` `/learn` `` 仅用于项目本地工作区规则，请勿用它直接编辑全局 `01/02` 规则文件；跨项目全局规则统一通过 `$lly-memory` 演进，以免触发 `global_instruction_drift`。

## 日常怎么用（触发时机、代理动作与你会收到的结果）

### 1. 复盘近期跨端会话或摸底项目（`$lly-memory`）

- **何时唤起**：刚打完一场复杂排障/多仓改造想沉淀可复用经验（含踩过的无效弯路），或刚切入一个陌生工程想快速看懂全貌时，在任意四端会话说：
  - 「`$lly-memory` 复盘最近围绕当前工程的协作会话，按归属沉淀经验」
  - 「`$lly-memory` 帮我快速看懂这个项目的核心链路与边界」
- **代理怎么处理**：
  - 在 T3 内优先通过原生 `t3_thread_list / read` 读取关联线程，并运行只读 `agent-memory digest --workspace <当前工程>` 提取本机四端同项目会话（自动过滤外目录工作仓并脱敏凭据）。
  - 对照现有规范与技能后，向您交付简洁的**六态归属建议单**：① 已有规范覆盖免写、② 一次性问题不持久化、③ 沉入确定性测试/脚本、④ 写入当前项目 `AGENTS.md`/ADR、⑤ 写入按需个人 `lly-*` 技能、⑥ 确属跨项目高频边界才生成全局规则 Diff 草案。

### 2. 记住、归并、修改或撤销协作规则

- **何时唤起**：直接说「记住一条本项目/跨项目规则：……」「把 `rule_a` 和 `rule_b` 合并精简」或「撤销 `rule_...`」。
- **代理怎么处理**：
  1. 运行只读 `agent-memory rule list` 与 `agent-memory rule plan`，向您展示 **Unified Diff**、`x / 8,192 B` 容量条与被替换原条款，等待您一次明确确认（在 T3 内可弹出原生确认卡片）。
  2. 您确认后，代理执行 `agent-memory rule apply/revoke --plan-hash <hash>`：项目规则更新当前仓库 `AGENTS.md`；全局规则在同一把排他锁内同时更新本机可编辑源 `global/AGENTS.md` 与本机已接入的全部宿主投影（离线立即可用），随后单独推送私有 Git 仓供他机同步。

### 3. 跨机同步与装机自检

```powershell
# 跨机拉取已发布的全局规范并同步至本机已接入宿主
agent-memory sync --dry-run
agent-memory sync --apply --plan-hash <preview-plan-hash>

# 安装/升级双根 lly-memory 技能、迁移旧版状态并自检（首次绑定本地规范仓加 --global-rules-source <dir>）
agent-memory setup --apply --global-rules-source <本地规范仓路径>
agent-memory doctor --format human
```

- 从 `v2.0` 或 `v0.5–v0.8` 升级时，`setup --apply` 会自动核验无未完成事务与无未入源规则，将四端旧 SQLite 绑定平滑迁入 `instruction-sync.json`，并自动清理旧 Codex 钩子（完整保留其他用户自定义钩子）与旧库。

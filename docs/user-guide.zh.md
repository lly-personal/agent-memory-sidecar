# Agent Memory 用户指南（v4.0）

- Status: active
- Owner layer: project_docs
- Last verified: 2026-12-07
- Evidence: [L3 接口规范](specs/interface.md)、[Global instruction sync v1](../specs/global-instruction-sync-v1.md)、[ADR 0087](decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)

## 一句话定位与四宿主同构边界

Agent Memory v4.0 让 **Codex、Antigravity / T3、Pi、Claude Code** 四个工具共享同一个按需轻量入口 **`$lly-memory`**（日常 0 字节常驻、0 毫秒每轮损耗），聚焦四件事：

1. **按同一 Git 仓跨四端复盘（`digest` + 六态归属）**：自动聚合主仓与全部 Worktree，接入 Antigravity T3/CLI 真实会话、Pi 按仓直滤与 `/tree` 活跃链、Claude 与 Codex，自动剥离系统模板噪音与凭据，将经验精准路由回原 Owner。
2. **防膨胀体检（`audit`）**：一键查清全局/项目规范字节水位、Antigravity 双分片余量、宪章悬空引用、过长条款与重叠候选。
3. **语义短名与低阻演进规则（`rule`）**：用可读且编辑不变的语义短名（兼容既有 `rule_<12hex>`）展示 Unified Diff 与 `x / 8,192 B` 容量条，用户一次确认后单锁原子落盘并联动同步本机四端。
4. **零克隆跨机同步（`sync`）**：用 `git fetch` + `git show` 零工作树克隆读取全局源，凭三态哈希防覆盖安全同步至四宿主。

| 宿主 | 技能唤起入口 | 全局规范投影 | 会话复盘方式 | 规则与审计 |
|---|---|---|---|---|
| **Codex** | `$lly-memory`（`~/.agents/skills/lly-memory`） | `~/.codex/AGENTS.md` | `digest`（含 Worktree） | `rule` + `audit` |
| **Antigravity · T3** | `$lly-memory`（`~/.agents/skills/lly-memory`） | `config/rules/01-global-charter.md` + `02-confirmed-rules.md`（各 `<= 24 KB`） | 原生 `t3_thread_*` MCP + `digest` | `rule` + `audit`（含 `24 KB` 预检） |
| **Pi** | `/skill:lly-memory` 或显式点名 | `~/.pi/agent/AGENTS.md` | `digest`（按仓直滤 + `/tree`） | `rule` + `audit` |
| **Claude Code** | `/lly-memory`（`~/.claude/skills/lly-memory`） | 显式接入 `~/.claude/CLAUDE.md` | `digest`（按仓直滤） | `rule` + `audit` |

## 日常怎么用

### 1. 复盘近期会话或体检规则
- 复盘：「`$lly-memory` 复盘最近围绕当前工程的协作会话，按六态归属沉淀经验」
- 审计：「`$lly-memory` 体检当前全局和项目规则的容量与重叠情况」

### 2. 新增、微调、归并或撤销规则
- 直接告诉代理想要新增或微调的规则，代理会先运行只读 `agent-memory rule plan --format human` 展示 **Unified Diff** 与 `x / 8,192 B` 容量条。
- 你确认后，代理持排他锁执行 `agent-memory rule apply ... --yes`（或 `--plan-hash <hash>`）：项目规则写入当前仓库 `AGENTS.md`；全局规则同时更新本机可编辑源与已接入四宿主投影，随时可 `rule revoke` 或 Git 回滚。

### 3. 跨机同步与装机自检
```powershell
agent-memory sync --dry-run --format human
agent-memory sync --apply
agent-memory setup --apply --global-rules-source <本地规范仓路径> --prune-legacy-cache
agent-memory doctor --format human
```

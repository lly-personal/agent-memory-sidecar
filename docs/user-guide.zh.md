# Agent Memory 用户指南（四宿主版）

- Status: active
- Owner layer: project_docs
- Last verified: 2026-12-03
- Evidence: [L3 接口规范](specs/interface.md)、[Core v1 contract](../specs/agent-memory-core-v1.md)、[ADR 0059](decisions/0059-bounded-behavior-set-evolution.zh.md)、[ADR 0070](decisions/0070-atomic-review-pack-rule-bundles.zh.md)、[ADR 0081](decisions/0081-capacity-preflight-and-owner-delivery.zh.md)、[ADR 0083](decisions/0083-multihost-capability-ladder.zh.md)、[ADR 0084](decisions/0084-retire-scheduled-scout-and-ux-convergence.zh.md)

## 一句话与四宿主能力边界

Agent Memory 以单一必遵行为源 `AGENTS.md` 为中心，按三阶能力阶梯（[ADR 0083](decisions/0083-multihost-capability-ladder.zh.md)）服务四个本机宿主：

| 宿主 | L1 全局规范同步 | L2 只读工程理解与复盘（Scout） | L3 确定性规则写入与撤销（Core） |
|---|---|---|---|
| **Codex** | 支持（`~/.codex/AGENTS.md`） | 支持（30 天历史 + 源码 + 可选规则预演） | **支持（唯一 L3 规则写入口）** |
| **Pi** | 支持（`~/.pi/agent/AGENTS.md`） | 候选支持（当前设计 + 当前会话可见记录，仅输出工程建议） | 不支持（不写规则） |
| **Claude Code** | 支持（`~/.claude/CLAUDE.md`，显式加入） | 候选支持（当前设计 + 当前会话可见记录，仅输出工程建议） | 不支持（不写规则） |
| **Antigravity** | 支持（双文件切分 `config/rules/01-global-charter.md` + `02-confirmed-rules.md`，单文件 `<= 24,000 B`，显式加入） | 候选支持（当前设计 + 当前会话可见记录，仅输出工程建议） | 不支持（不写规则） |

> **Antigravity `/learn` 使用边界**：Antigravity 原生 `` `/learn` `` 仅用于**项目本地工作区规则**，**不要**用它改写由 L1 受管同步的全局 `config/rules/01-global-charter.md` / `02-confirmed-rules.md`；手动改写受管全局文件会触发 L1 `instructions sync` 漂移阻断或跨宿主脑裂。全局跨宿主规则统一在 Codex 通过明确授权发布，再由 L1 同步到四宿主。

## 常用入口（何时说什么、你会收到什么）

1. **同步四宿主全局规范（L1 规范同步）**：说「`同步并部署本机 Agent Memory`」（由 Anchor 校验不可变 Release 后调用 verified portable 的 `instructions sync`）。系统先返回目标哈希与 `plan_hash` 预览，无漂移时按授权同步全部已加入宿主，漂移时原地停止不强行覆盖。
2. **安装或升级四宿主能力（Core / Plugin / Skills）**：由维护者在本仓显式预览 `python -B scripts/deploy_multihost.py --dry-run --version <vX.Y.Z>`，核对变更范围后再另行授权执行 `--apply --version <vX.Y.Z>`（此命令会跨四宿主调和工作站、插件与技能副本，不是单纯的 L1 规范同步）。
3. **看懂一个陌生工程（不改代码）**：在目标工程会话中说「`看懂当前工程全貌`」或「`梳理当前工程的角色、场景和操作流程`」。Scout 只读源码与正式文档，在当前聊天返回分点简报（目标、主流程、关键交接、异常恢复）和同源 Markdown 完整报告链接（含分组 Mermaid 架构图与折叠明细表）。
4. **深度复盘项目与沉淀建议**：按所在宿主调用显式入口：
   - **Codex**：发送「`$global-owner-scout 复盘当前项目`」（支持 30 天历史与规则预演，允许用 `确认 <card_id>@<selection_token>` 单选或整包原子写入）；
   - **Pi**：发送「`/skill:global-owner-scout 复盘当前项目`」（只读输出当前会话可见记录与工程建议，不写规则）；
   - **Claude Code**：发送「`/agent-memory-sidecar:global-owner-scout 复盘当前项目`」（首次复盘前需先按 README 经 `prepare_claude_runtime.mjs` 准备本地插件 SDK；只读输出工程建议，不写规则）；
   - **Antigravity**：在目标工程对话中点名调用 `global-owner-scout` 技能复盘当前项目（只读输出工程建议，不写规则）。
5. **日常记住、查看、编辑或撤销规则（Codex L3）**：普通工作保持安静。明确说「记住……」「查看本项目和跨项目规则」「把 `rule_...` 修改为……」「撤销 `rule_...`」即可；明确且无歧义的「记住」本身就是一次授权，不再二次追问。

## 日常规则治理边界（Codex L3）

提出新规则前，Agent 先核对实际规则与当前任务已读取的项目规范：

- **已覆盖**：说明无需新增，不写文件。
- **修正旧规则 / 合并重叠规则**：用 `--supersedes` 原子替换旧规则，展示精确前后对比，不堆积近似规则。
- **项目事实、架构或长流程**：路由到对应项目文档或 Skill，不塞进 `AGENTS.md` 受管块。
- **含义不清**：只展示澄清草案，不创建 `待确认` token，不写文件。

### 什么适合成为规则

规则必须降低未来重复解释或纠正成本，并明确 `When`（何时适用）、`Do`（做什么）、`Skip`（何时跳过）、`scope`（本项目或跨项目）、`why` 与 `evidence`。一次性要求、猜测、敏感信息以及项目专属事实不进入 Agent Memory。

### 作用域与容量预演

- **本项目**：写入当前 primary folder 根目录的 `AGENTS.md`；非空 `AGENTS.override.md` 会使对应规则显示为 `已停用`。
- **跨项目**：同时写入绑定的私有 Git 规范源和本机 `~/.codex/AGENTS.md`；提交并推送私有源后，再经 L1 同步到其余已加入宿主。
- **容量预演**：写入前只读预演单条（1 KiB）与整块（8 KiB）工程预算；超限时准确指出阻断处并保留全部原条款与例外，不靠盲目删词硬塞，也不用可选记忆笔记替代正式规则。

## Scout 交付与续接说明

- **默认消费面**：四宿主统一默认输出轻量 Markdown 简报与同源只读报告（内置分组 Mermaid 图与可折叠附录）；Codex 按需支持单平面交互 HTML 视图（无原生桥接时提供一键复制续接定位）。
- **自然续接**：围绕报告中的某模块、路径或建议追问时，Agent 沿原报告哈希恢复上下文，不重跑普查，也不把讨论或点击视为写入授权。
- **原报告原子确认（Codex）**：从 Review Pack 精确选择一张或多张可确认卡后，系统在最新 Owner 快照上联合重算并整包原子提交（全部成功，或零写入）。
- **已退役路径**：原长期暂停的 Scheduled 周期复盘分支已随 [ADR 0084](decisions/0084-retire-scheduled-scout-and-ux-convergence.zh.md) 退役，日常复盘统一通过上述交互入口完成。

## 状态与失败含义

- **`待确认`**：当前作用域存在未过期（最长 24 小时）proposal token。
- **`生效中`**：实际目标文件中存在可解析规则且未被 override 屏蔽（数据库、Git 提交或口头声明均不能单独证明）。
- **`已停用`**：规则已撤销或被 override 屏蔽；当前会话可能保留已加载旧指令，须在新任务验证生效。
- **`未保存` / `未部署` / `未证明`**：分别表示未通过授权/作用域校验、未通过漂移/容量/权限检查、或已部署但尚缺真实新任务自然采用证据。Global 操作返回 `publication_required=true` 时，跨设备传播以私有 Git 推送及 L1 同步完成为准。

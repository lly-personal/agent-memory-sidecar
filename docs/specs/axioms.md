# Agent Memory L1 设计公理（v2.0）

- Status: active
- Owner layer: project_docs
- Applies when: 设计、评审或变更 Agent Memory 的产品目标、行为权威、授权、隐私、证据或发布边界。
- Avoid when: 只执行普通项目工作或不改变机制语义的机械修改。
- Last verified: 2026-12-04
- Evidence: [Core v1 ADR](../decisions/0057-agent-memory-core-v1.zh.md)、[Runtime storage policy ADR](../decisions/0058-persistent-runtime-journal.zh.md)、[有界规则集演化 ADR](../decisions/0059-bounded-behavior-set-evolution.zh.md)、[白名单公开分发 ADR](../decisions/0072-allowlisted-public-distribution-lane.zh.md)、[公开工程权威切换 ADR](../decisions/0073-public-engineering-authority-cutover.zh.md)、[确定性 Release 发布 ADR](../decisions/0077-deterministic-release-promotion.zh.md)、[完整容量预演与正式 Owner 交付 ADR](../decisions/0081-capacity-preflight-and-owner-delivery.zh.md)、[多宿主三阶能力阶梯 ADR](../decisions/0083-multihost-capability-ladder.zh.md)、[v2.0 架构消融与收敛 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)

## 产品定义

Agent Memory 不是通用记忆数据库，也不是后台审计或工作站重型编排器，而是**用户授权的有界协作规则发布器 + 多宿主全局指令同步器**：

> 将相对于现有全局与项目 authority 仍然必要的行为增量，经明确授权后以可读 Unified Diff 和容量预算可靠发布到正确作用域的 `AGENTS.md`，按需同步至已接入的多宿主，并确保随时可查看、演化与撤销。

连续性价值由以下乘积决定：

```text
正确规则 × 正确作用域 × 实际加载 × 行为采用 × 可撤销
```

任一项为零，都不能声称连续性成立：

1. 普通任务保持完全安静，不注入被动发现提示，不产生额外过程播报。
2. 未经明确授权的内容不得进入长期指令。
3. `生效中` 只来自实际 target 中可解析且未被 `AGENTS.override.md` 屏蔽的规则。
4. 写入或撤销前先给可读 Unified Diff 与受管块字节预算；超限直接阻断，不自动删旧规则或降级到可选记忆笔记。
5. 后续新任务采用规则；撤销后的新任务不再从该 owner 获得规则。
6. 失败只报告已证明层级，不以数据库行、Git 提交或口头声明冒充生效。

## 八条公理

| 公理 | 强制边界 | 禁止项 |
| --- | --- | --- |
| 连续性价值 | 新实体必须直接降低未来重复说明或错误行动。 | 只增加流程、状态机或内部报告。 |
| 用户授权 | Agent 可归纳草案与预览差异；只有用户能授权长期变更。 | 自动批准、沉默即同意、用可被 Agent 代答的终端交互冒充用户确认。 |
| 单一行为权威 | 必须执行的规则只存在于实际生效的 `AGENTS.md`。 | 把 SQLite、Memories、Hook、Skill、Git 源当作第二行为 owner。 |
| 概率与确定性分离 | 语义归纳由模型完成；授权消费、作用域、预算、文件事务与撤销确定执行。 | 用关键词匹配或模型自述替代一次性事件绑定。 |
| 最小持久化 | 只保存有期限的事件 hash/ref、单次消费记录与安装绑定元数据。 | 保存原始 prompt、回复、规则正文或候选草稿库。 |
| 证据不可跨级 | 配置、传输、部署、发布、自然采用与收益分别陈述。 | 用测试、Doctor、Hook 输出或文件一致冒充真实新任务采用。 |
| 可逆与诚实失败 | 规则可替换、归并、撤销；未决事务或漂移一律 fail-closed 保留现场。 | 隐藏部分完成、静默覆盖漂移或盲目重试已消费授权。 |
| 奥卡姆约束 | 只保留闭环必需的 owner、CLI 命令与单源薄入口。 | 后台发现、通用记忆库、重型工作站观测器、重复技能副本。 |

## 有界行为增量与文件安全

- **权威不重复**：项目或全局既有规范已覆盖的行为，不重复写入受管块；项目专属事实或长流程留在项目文档或对应 Skill，不塞进 `AGENTS.md`。
- **容量背压独立于宿主上限**：单规则 `1,024 B`（UTF-8 LF）、受管块 `8,192 B`（目标物理换行）是防止上下文膨胀的独立编辑预算，区别于 Antigravity `24,000 B` 单文件物理上限。超限拒绝整次修订，不提供自动淘汰、TTL、LRU 或后台压缩。
- **合并与路由守恒**：替换或合并多条规则时，须在差异预览中逐条明示被替换的 `When / Do / Skip`，不得为凑字节静默删掉边界或例外。
- **物理路径控制权**：owner、Store、Skill 与发布产物内拒绝用户或仓库可控的 symlink、junction/reparse、非普通文件与多硬链接；操作系统拥有的 POSIX 顶层目录映射（如 macOS `/var -> /private/var`）不误判为漂移。Windows 私有 Store ACL 按实际授权主体判定，Codex 技能安装保持 `os.mkdir()` 继承父目录 `CodexSandboxUsers` 权限。

## 产品分层与能力阶梯

- **L1 · 全局指令按需同步（四宿主）**：`agent-memory sync [--dry-run | --apply]`（兼容 `instructions sync`）从 canonical Git 已发布 `origin/main` 隔离读取完整 `global/AGENTS.md`，物化到已接入的 **Codex**（`AGENTS.md`）、**Pi**（`AGENTS.md`）、显式接入的 **Claude Code**（`CLAUDE.md`）与 **Antigravity**（确定性拆分为 `config/rules/01-global-charter.md` 与 `02-confirmed-rules.md`，单文件 `<= 24,000 B`），并支持精确退场 `--unenroll-claude` / `--unenroll-antigravity`。详见 [global-instruction-sync-v1.md](../../specs/global-instruction-sync-v1.md)。
- **L3 · 规则审批与受控写入（Codex-only）**：`agent-memory rule list | plan | apply | revoke` 与极简 `<=48 B` `UserPromptSubmit` / `compact` 锚点仅对 Codex 开放。Pi、Claude Code 与 Antigravity 在通过正式 ADR 批准不可伪造的宿主原生确认原语前，严禁新增写入代码或宿主 Hook（[ADR 0083](../decisions/0083-multihost-capability-ladder.zh.md)）。
- **已退役外围面（[ADR 0085](../decisions/0085-v2-ablation-and-core-convergence.zh.md)）**：`global-owner-scout`、`agent-memory-workstation-bootstrap`、`engineering-contract-review`、被动每轮 `AMBIENT_V4` 发现提示、`proposal` 令牌仪式与 `core-cutover` 已在 v2.0 正式退役；历史回滚与 pre-Core-v1 两跳升级锚点保留在不可变版本 `v0.8.0`。
- **公开分发与冷启动单源薄入口**：wheel/sdist 交付纯 Core CLI；`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/` 作为唯一单源薄入口，校验不可变 GitHub Release 后完成 Core 安装或同步，不复制实现、不携带私有 Owner 或历史证据。

## 证据阶梯

证据严格分层，低层不代签高层：

1. `configured_readiness`（配置、Schema、不可变运行时与安装读回一致）
2. `native_ingress`（宿主原生事件进入 Hook）
3. `transport_observed`（极简 `approval_ref` 锚点送达）
4. `instruction_deployed`（实际 `AGENTS.md` 通过解析、漂移与读回校验）
5. `model_adoption_observed`（真实新任务可见采用）
6. `continuity_observed`（后续任务采用且撤销后不再采用）
7. `product_effect_observed`（长期重复纠正成本下降）

工程验证与发布门禁覆盖前四层并隔离于真实个人 Global Owner；真实日常体验、自然采用与跨设备升级始终按实际观察独立报告。

## 非目标

v2.0 不提供：

- 通用知识记忆库、对话历史导入、项目复盘流水线或交互式项目地图 SPA；
- 每轮后台被动发现提示、自然语言审批猜测或可被 Agent 代答的终端确认；
- 自动规则压缩、TTL/LRU 淘汰、后台 GC 或自动 Git 推送；
- 重型多宿主工作站状态观测器或重复技能分发副本。

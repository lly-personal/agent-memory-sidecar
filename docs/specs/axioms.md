# Agent Memory L1 设计公理（v3.0）

- Status: active
- Owner layer: project_docs
- Applies when: 设计、评审或变更 Agent Memory 的产品目标、行为权威、授权、隐私、证据或发布边界。
- Avoid when: 只执行普通项目工作或不改变机制语义的机械修改。
- Last verified: 2026-12-04
- Evidence: [有界规则集演化 ADR](../decisions/0059-bounded-behavior-set-evolution.zh.md)、[白名单公开分发 ADR](../decisions/0072-allowlisted-public-distribution-lane.zh.md)、[公开工程权威切换 ADR](../decisions/0073-public-engineering-authority-cutover.zh.md)、[确定性 Release 发布 ADR](../decisions/0077-deterministic-release-promotion.zh.md)、[完整容量预演与正式 Owner 交付 ADR](../decisions/0081-capacity-preflight-and-owner-delivery.zh.md)、[v2.0 架构消融与收敛 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)、[v3.0 同权限状态机消融与四宿主同构收敛 ADR](../decisions/0086-v3-four-host-isomorphic-convergence.zh.md)

## 产品定义

Agent Memory 不是通用记忆数据库，也不是后台常驻状态机，而是**四宿主同构的有界协作规则发布器、工作区按需会话复盘分流器与全局指令同步器**：

> 将跨端真实会话中值得复用的经验按六态归属精准路由回原 Owner；对确需常驻的协作边界，经可读 Unified Diff、容量标尺与用户明确确认后，在排他文件锁与前像哈希校验下发布到目标 `AGENTS.md`，同步至四宿主，并确保随时可查看、归并与撤销。

连续性价值由以下乘积决定：

```text
正确归属 × 正确规则 × 正确作用域 × 实际加载 × 行为采用 × 可撤销
```

任一项为零，都不能声称连续性成立：

1. 普通任务保持完全安静，零每轮钩子、零被动提示注入、零后台子进程损耗。
2. 未经用户在当前会话审查 Diff 并明确确认的内容不得进入长期指令。
3. `生效中` 只来自实际 target 中可解析且未被 `AGENTS.override.md` 屏蔽的规则。
4. 写入或撤销前先经 `rule plan` 生成可读 Unified Diff、`x / 8,192 B` 预算条与 `plan_hash`；超限直接阻断，不自动删旧规则或降级到可选记忆笔记。
5. 跨端经验先按六态归属分流（已覆盖免写 / 暂不持久化 / 确定性门禁脚本 / 当前项目规范 / 按需个人技能 / 全局受管块），有效经验与已证伪反模式一并归入原 Owner，不堆进常驻规则块。
6. 失败只报告已证明层级，不以 Git 提交或口头声明冒充生效。

## 八条公理

| 公理 | 强制边界 | 禁止项 |
| --- | --- | --- |
| 连续性价值 | 新实体必须直接降低未来重复说明或重复踩坑。 | 只增加流程、状态机或内部报告。 |
| 用户确认 | Agent 负责草案与 `rule plan` 预演；用户明确确认后才可执行 `rule apply / revoke --plan-hash`。 | 静默改规、跳过 Diff 预演、用 Agent 可自答的交互脚本冒充确认。 |
| 单一行为权威 | 必须执行的常驻规则只存在于实际生效的 `AGENTS.md`（及对应宿主投影）。 | 把数据库、Memories、Hook、Skill 或 Git 源当作第二行为 owner。 |
| 概率与确定性分离 | 语义归纳与六态路由由模型完成；排他锁、前像哈希、预算、多端同写与回滚确定执行。 | 无锁覆盖、跳过前像哈希或静默裁减被替换条款。 |
| 零数据库最小状态 | 仅在 `instruction-sync.json` 保存已接入宿主目录、可编辑源路径与文件摘要。 | 维护本地 SQLite 事件表、保存原始 prompt 或候选草稿库。 |
| 证据不可跨级 | 配置、落盘、远端发布、自然采用与收益分别陈述。 | 用测试、`doctor` 或文件一致冒充真实新任务采用。 |
| 可逆与诚实失败 | 规则可替换、归并、撤销；未决恢复日志或漂移一律 fail-closed 保留现场。 | 隐藏部分完成、静默覆盖漂移或绕过排他锁。 |
| 奥卡姆与同构约束 | 四端共享同一 `agent-memory` CLI 与单一按需 `lly-memory` 技能投影。 | 单端特权钩子、三套宿主专有插件缓存或虚荣砍掉真实文件安全护栏。 |

## 有界行为增量与文件安全

- **六态归属防膨胀**：项目或全局既有规范已覆盖的行为（`already_covered`）及一次性上下文（`no_persistent_owner`）不写入；可由确定性测试/脚本拦截的归门禁脚本；项目专属事实归项目 `AGENTS.md`/ADR；低频专有工作流归按需个人技能（日常 0 字节负担）；仅跨项目高频通用边界进入全局受管块。
- **容量背压独立于宿主上限**：单规则 `1,024 B`（UTF-8 LF）、受管块 `8,192 B`（目标物理换行）是防止上下文膨胀的独立编辑预算，区别于 Antigravity `24,000 B` 单文件物理上限。超限拒绝整次修订，不提供自动淘汰、TTL、LRU 或后台压缩。
- **合并与路由守恒**：替换或合并多条规则时，须在差异预览中逐条明示被替换的 `When / Do / Skip`，不得为凑字节静默删掉边界或例外。
- **物理路径控制权**：owner、同步状态、Skill 与发布产物内拒绝用户或仓库可控的 symlink、junction/reparse、非普通文件与多硬链接；操作系统拥有的 POSIX 顶层目录映射（如 macOS `/var -> /private/var`）不误判为漂移。技能安装保持 `os.mkdir()` 继承父目录权限（含 Windows `CodexSandboxUsers`）。

## 四宿主同构能力面

- **Sync · 全局指令按需同步**：`agent-memory sync [--dry-run | --apply --plan-hash <hash>]` 从 canonical Git 已发布 `origin/main` 隔离读取完整 `global/AGENTS.md`，物化到已接入的 **Codex**（`AGENTS.md`）、**Pi**（`AGENTS.md`）、显式接入的 **Claude Code**（`CLAUDE.md`）与 **Antigravity**（确定性拆分为 `config/rules/01-global-charter.md` 与 `02-confirmed-rules.md`，单文件 `<= 24,000 B`），并支持精确退场 `--unenroll-claude` / `--unenroll-antigravity`。
- **Digest & Retro · 工作区有界会话复盘**：`agent-memory digest [--workspace <dir>]` 只读提取当前项目工作区下的本机四端会话关键决策并自动脱敏凭据（Pi 沿活跃分支链过滤废弃分支，T3 配合原生 `t3_thread_*` MCP），支撑 `$lly-memory` 按需复盘与六态分流。
- **Rule · 四宿主受控写入与撤销**：`agent-memory rule list | plan | apply | revoke` 在四宿主平权运行；全局变更在同一把排他锁内同时更新 `editable_source_root/global/AGENTS.md` 与本机全部已接入宿主投影，离线立即可用。
- **公开分发与冷启动单源薄入口**：wheel/sdist 交付纯标准库 Core CLI；`skills/lly-memory/` 提供四端统一按需技能；`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/` 保留 `<=200` 行不可变 Release 校验安装器供新机冷启动使用。

## 证据阶梯

1. `configured_readiness`（同步状态、技能回执与 `doctor` 读回一致）
2. `instruction_deployed`（实际 `AGENTS.md` 及已接入宿主投影通过解析、漂移与读回校验）
3. `model_adoption_observed`（真实新任务可见采用）
4. `continuity_observed`（后续任务采用且撤销后不再采用）
5. `product_effect_observed`（长期重复纠正成本下降）

工程验证与发布门禁覆盖前两层并隔离于真实个人 Global Owner；真实日常体验、自然采用与跨设备升级始终按实际观察独立报告。

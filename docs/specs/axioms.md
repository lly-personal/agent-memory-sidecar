# Agent Memory L1 设计公理（v4.0）

- Status: active
- Owner layer: project_docs
- Applies when: 设计、评审或变更 Agent Memory 的产品目标、行为权威、授权、隐私、证据或发布边界。
- Avoid when: 只执行普通项目工作或不改变机制语义的机械修改。
- Last verified: 2026-12-07
- Evidence: [有界规则集演化 ADR](../decisions/archive/0059-bounded-behavior-set-evolution.zh.md)、[v2.0 架构消融与收敛 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)、[v3.0 四宿主同构收敛 ADR](../decisions/0086-v3-four-host-isomorphic-convergence.zh.md)、[v4.0 深层消融与低阻收敛 ADR](../decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)

## 产品定义

Agent Memory 是**四宿主同构的有界协作规则发布器、跨 Worktree 会话复盘分流器与全局指令同步器**：

> 按同一 Git 仓聚合四端真实会话并去噪，通过六态归属将经验路由回原 Owner；对确需常驻的协作边界，以稳定语义短名、可读 Unified Diff 与容量标尺经用户一次明确确认后原子落盘并同步四端，随时可审、可改、可撤。

连续性价值由以下乘积决定：

```text
正确归属 × 正确规则 × 正确作用域 × 实际加载 × 行为采用 × 可撤销
```

任一项为零，都不能声称连续性成立：

1. 普通任务保持完全安静，零钩子、零被动注入、零后台常驻开销。
2. 未经用户在当前会话审查 Diff 并明确确认的内容不得进入长期指令。
3. `生效中` 只来自实际 target 中可解析且未被 `AGENTS.override.md` 屏蔽的规则。
4. 写入或撤销前先经 `rule plan` 展示 Unified Diff 与 `x / 8,192 B` 预算条；超限直接阻断，不自动淘汰旧规则。
5. 跨端经验先按六态归属分流，并辅以只读 `audit` 防膨胀，不把低频流程或一次性排障塞进常驻指令。
6. 证据不可跨级：配置就绪、本地落盘、公开不可变发布、冷启动试跑与自然采用分别陈述。

## 八条公理

| 公理 | 强制边界 | 禁止项 |
| --- | --- | --- |
| 连续性价值 | 新条款必须直接降低未来重复纠正或返工成本。 | 堆砌流程仪式、重复副本或无用字段。 |
| 用户确认 | Agent 负责草案与 `rule plan` 预演；用户审查 Diff 并明确确认后执行 `apply` / `revoke`。 | 静默改规、跳过 Diff 预演或用繁琐哈希抄写制造绕行。 |
| 单一行为权威 | 必须执行的常驻规则只存在于实际生效的 `AGENTS.md`（及对应宿主投影）。 | 把数据库、Memories、Hook、Skill 或远端缓存当作第二权威。 |
| 概率与确定性分离 | 语义归纳与六态路由由模型完成；单文件锁、原子替换、三态哈希与容量红线确定执行。 | 无锁覆盖、越界多租户内核代码或静默裁减既有条款。 |
| 稳定身份与最小状态 | 规则主键用语义短名（兼容旧 `rule_<12hex>`）；状态仅存 `instruction-sync.json`。 | 改一字即断引用、维护 SQLite 库或保留双份恢复日志。 |
| 证据不可跨级 | 测试、发版、部署、冷启动试跑与自然采用各自独立取证。 | 用单测或 `doctor` 冒充真实新任务采用。 |
| 可逆与诚实失败 | 漂移冲突 fail-closed，所有规则变更可经 Git 或 `rule revoke` 精确回退。 | 静默覆盖用户手改文件或隐藏部分失败。 |
| 奥卡姆与同构约束 | 四端共享精简标准库核心与单一真源 `skills/lly-memory/SKILL.md`。 | 多份源码漂移拷贝、过拟合防御或单端特权锁死。 |

## 有界行为增量与文件安全

- **六态归属与 `audit` 防膨胀**：优先复用既有规范、测试脚本、项目文档或按需个人技能；仅跨项目高频边界进入全局受管块。
- **独立编辑预算与宿主红线**：单规则 `1,024 B`、受管块 `8,192 B` 防止上下文膨胀；Antigravity 双分片单文件 `<= 24,000 B`（`12,000 B` 软预警）防止宿主静默截断。
- **同 UID 真实安全底线**：同目录临时文件 `fsync` + `os.replace`、`lstat` 拒绝符号链接/重解析点写穿、单文件排他锁、`os.mkdir()` 保持 Windows 继承 ACL、密文模式拦截。

## 证据阶梯

1. `configured_readiness`（状态清单、技能回执与 `doctor` 读回一致）
2. `instruction_deployed`（实际 `AGENTS.md` 及四宿主投影通过解析、漂移与读回校验）
3. `cold_start_verified`（独立新会话仅凭公开入口完成真实任务）
4. `model_adoption_observed`（真实新任务可见采用）
5. `continuity_observed` / `product_effect_observed`（跨会话稳定生效、可撤销且长期降本）

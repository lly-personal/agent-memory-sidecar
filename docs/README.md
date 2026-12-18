# Documentation Read Order (v4.1)

- Status: active
- Owner layer: project_docs
- Applies when: 定位 Agent Memory v4.1 的当前规范、用户文档、实现契约或历史决策。
- Avoid when: 小范围源码查找即可回答。
- Last verified: 2026-12-18
- Evidence: [L1](specs/axioms.md)、[L2](specs/topology.md)、[L3](specs/interface.md)、[ADR 0085](decisions/0085-v2-ablation-and-core-convergence.zh.md)、[ADR 0086](decisions/0086-v3-four-host-isomorphic-convergence.zh.md)、[ADR 0087](decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)

## 当前 v4.1 权威路径

按以下顺序阅读：

1. [`AGENTS.md`](../AGENTS.md)：仓库内 Agent 的设计与验证边界。
2. [`COMPATIBILITY.md`](../COMPATIBILITY.md)：版本兼容矩阵、Anti-Snowball Freeze Gate 与四宿主同构能力表。
3. [`specs/axioms.md`](specs/axioms.md)：L1 产品公理、六态归属、预算与证据边界。
4. [`specs/topology.md`](specs/topology.md)：L2 系统拓扑、单所有权、无 SQLite 状态与公开分发边界。
5. [`specs/interface.md`](specs/interface.md)：L3 CLI 命令面、`plan_hash` 锁内校验、`digest` 会话摘要与安装自检接口。
6. [`domain.md`](../domain.md)：当前统一领域词汇。
7. [`specs/agent-memory-core-v1.md`](../specs/agent-memory-core-v1.md)：Core 锁与容量门禁可执行契约。
8. [`specs/global-instruction-sync-v1.md`](../specs/global-instruction-sync-v1.md)：四宿主全局指令同步与退场契约。
9. [`specs/public-distribution-v1.md`](../specs/public-distribution-v1.md) 与 [`specs/release-promotion-v1.md`](../specs/release-promotion-v1.md)：公开分发与不可变 Release 转正契约。
10. [`specs/public-authority-cutover-v1.md`](../specs/public-authority-cutover-v1.md)：公开工程权威边界。
11. [`user-guide.zh.md`](user-guide.zh.md) 与 [`README.md`](../README.md)：日常使用、安装与运维操作。
12. [`ADR 0087`](decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)、[`ADR 0086`](decisions/0086-v3-four-host-isomorphic-convergence.zh.md) 与 [`ADR 0085`](decisions/0085-v2-ablation-and-core-convergence.zh.md)：v4 同权限消融、四端同构收敛与 v2 收敛决策。
13. [`knowledge/README.md`](knowledge/README.md)：平台事实边界索引。

若活动来源冲突，L1 决定原则，L2 决定 owner，L3 与 `specs/` 决定接口；先修正规范再改代码。

## 历史与归档边界

- 活跃 ADR 仅保留 [ADR 0085](decisions/0085-v2-ablation-and-core-convergence.zh.md)–[ADR 0087](decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)；已退场的 v1–v3 ADR（0057–0084）归档于 `docs/decisions/archive/`，ADR 0001–0056 仅保留在历史归档中。
- `v3.0.0` 留作 pre-v3 SQLite/Hook 升级桥接锚点，`v2.0.0` 留作最后一代 SQLite/Hook 锚点，`v0.8.0` 留作 Scout/Bootstrap 历史锚点。
- [`operator-reference.zh.md`](operator-reference.zh.md) 与 [`codex-desktop-setup.md`](codex-desktop-setup.md) 仅作历史快照参考，不指导当前 v4.1 操作。
- 需要考古历史归档时只能只读参考；任何仍影响当前行为的理由必须回到公开 `main` 的活跃规范或 ADR。

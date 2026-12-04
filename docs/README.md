# Documentation Read Order (v2.0)

- Status: active
- Owner layer: project_docs
- Applies when: 定位 Agent Memory v2.0 的当前规范、用户文档、实现契约或历史决策。
- Avoid when: 小范围源码查找即可回答。
- Last verified: 2026-12-04
- Evidence: [L1](specs/axioms.md)、[L2](specs/topology.md)、[L3](specs/interface.md)、[ADR 0057](decisions/0057-agent-memory-core-v1.zh.md)、[ADR 0058](decisions/0058-persistent-runtime-journal.zh.md)、[ADR 0059](decisions/0059-bounded-behavior-set-evolution.zh.md)、[ADR 0072](decisions/0072-allowlisted-public-distribution-lane.zh.md)、[ADR 0073](decisions/0073-public-engineering-authority-cutover.zh.md)、[ADR 0077](decisions/0077-deterministic-release-promotion.zh.md)、[ADR 0081](decisions/0081-capacity-preflight-and-owner-delivery.zh.md)、[ADR 0083](decisions/0083-multihost-capability-ladder.zh.md)、[ADR 0085](decisions/0085-v2-ablation-and-core-convergence.zh.md)

## 当前 v2.0 权威路径

按以下顺序阅读：

1. [`AGENTS.md`](../AGENTS.md)：仓库内 Agent 的设计与验证边界。
2. [`COMPATIBILITY.md`](../COMPATIBILITY.md)：版本兼容矩阵、Anti-Snowball Freeze Gate 与四宿主 L3 ADR 门禁。
3. [`specs/axioms.md`](specs/axioms.md)：L1 产品公理、预算与证据边界。
4. [`specs/topology.md`](specs/topology.md)：L2 系统拓扑、单所有权、零迁移 Store 与公开分发边界。
5. [`specs/interface.md`](specs/interface.md)：L3 CLI 命令面、Unified Diff 预览、Hook 锚点与薄安装脚本接口。
6. [`domain.md`](../domain.md)：当前统一领域词汇。
7. [`specs/agent-memory-core-v1.md`](../specs/agent-memory-core-v1.md)：Core 运行时与存储可执行契约。
8. [`specs/global-instruction-sync-v1.md`](../specs/global-instruction-sync-v1.md)：L1 四宿主全局指令同步契约。
9. [`specs/public-distribution-v1.md`](../specs/public-distribution-v1.md) 与 [`specs/release-promotion-v1.md`](../specs/release-promotion-v1.md)：公开分发与不可变 Release 转正契约。
10. [`specs/public-authority-cutover-v1.md`](../specs/public-authority-cutover-v1.md)：公开工程权威边界。
11. [`user-guide.zh.md`](user-guide.zh.md) 与 [`README.md`](../README.md)：日常使用、安装与运维操作。
12. [`ADR 0085`](decisions/0085-v2-ablation-and-core-convergence.zh.md)：v2.0 架构消融、L1 升格与 L3 体验收敛决策。
13. [`ADR 0058`](decisions/0058-persistent-runtime-journal.zh.md)：短生命周期 Hook 的 SQLite `PERSIST / NORMAL` 策略。
14. [`knowledge/README.md`](knowledge/README.md)：平台事实边界索引。

若活动来源冲突，L1 决定原则，L2 决定 owner，L3 与 `specs/` 决定接口；先修正规范再改代码。

## 历史与归档边界

- 当前公开树保留仍需解释演进脉络的历史 ADR 与 `docs/evidence/` 日期记录；ADR 0001–0056 的旧正文只保留在冻结的私有工程归档中，不是当前实现输入。
- ADR 0052 的 trusted-device bootstrap 前提已被 ADR 0069 与 ADR 0085 取代；ADR 0061/0062 的 Scheduled 中央传输尝试已先后被 ADR 0063、ADR 0084 与 ADR 0085 退役。
- Global Owner Scout、Workstation Bootstrap、Engineering Contract Review、被动 `AMBIENT_V4` 发现提示与 `core-cutover` 已在 `v2.0.0` 正式退役；如需回看或为 pre-Core-v1 旧库执行两跳迁移，请使用不可变历史标签 `v0.8.0`。
- [`operator-reference.zh.md`](operator-reference.zh.md) 与 [`codex-desktop-setup.md`](codex-desktop-setup.md) 仅作历史快照参考，不指导当前 v2.0 操作。
- 需要考古历史归档时只能只读参考；任何仍影响当前行为的理由必须回到公开 `main` 的活跃规范或 ADR。

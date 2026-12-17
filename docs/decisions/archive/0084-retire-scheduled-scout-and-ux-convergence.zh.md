# ADR 0084: 退役 Scheduled Scout、收敛四宿主 UX 与发布前隔离验证门禁

- Status: accepted
- Date: 2026-12-03
- Supersedes: ADR 0065 / 0067 / 0068 中关于 Scheduled Scout 周期运行、`rolling_72h`、`::inbox-item` 包装及 Bootstrap `apply_enrollment` / Enrollment Pack / Host Profile 的活跃契约；更新 ADR 0079 中 Scout 交互呈现策略
- Historical rollback anchor: `v0.7.7`（最后包含暂停态 Scheduled 分支的不可变版本）

## 背景与改变判断的事实

1. **Scheduled Scout 已长期失活且阻塞基线收敛**：自 2026-08-11 起，Scheduled Scout 持续处于 `PAUSED / 0 of 14`（宿主 `thread_source=automation` 原生任务索引未取得终态），并残留淘汰模型常量 `gpt-5.6-sol` 与 ~450 LOC 仅供暂停分支消费的校验/渲染/注册代码。
2. **四宿主主消费面体验瓶颈在 Markdown，而非重构多层 HTML SPA**：`global-owner-scout` 在四宿主默认输出 Markdown 简报与审阅包，当前简报存在分号长墙与 `inspect` 幻影组件文案，报告存在全貌/表格/无分组 Mermaid 三重重复、未折叠技术附录与英文标签泄漏；而默认落盘的可选 `assets/project-map.html` 实测未通过触控、对比度与窄屏门禁，且多页签 + 自研 SVG 路由违背单平面克制原则。
3. **高密指令负载与发布后体验断层**：常驻/冷启动文档与 Skill 存在重复说教；仅靠单测和单点自检难以拦截过拟合行为在真实未见工程上的心智与交互断裂。

## 决策

1. **精准退役 Scheduled Scout 专属分支（零新增 `*_vN` 契约）**：
   - 退役 `rolling_72h`、`surface == "scheduled"`、`::inbox-item` 包装、`PILOT_MODEL = "gpt-5.6-sol"`、Bootstrap `apply_enrollment` 模式及 `enrollment.py` 中的 `validate-pack` / `render-pack` / `validate-profile` / `write-profile` / `validate-prompt`。
   - **明确保留活消费者与线格式兼容**：保留交互式 `verify_visible_output.py` 守恒门禁、保留 `enrollment.py` 的 `inspect-project` / `install-scout` / `install-skill` / `tree_hash` / `self-test`、保留 `source_cutover.py` 现行 `workstation-reconcile` 升级与回滚引擎、保留 `core_cutover.py`、`validate_output_selftest.py`（解压便携包 `--self-test`）及 `rule_bundle_preview_v1` 只读兼容。Project v5–v8 的 `read_only_proof` 仍保持既有字段集（`host_automation_memory_*` 固定要求 `false`），Delivery v1/v2 固定 `wrapper_count=0`，Deployment Pack v4 固定 `consumer_activation.scheduled="unchanged"`，不升级任何契约版本号。
2. **Scout 呈现收敛为「Markdown 优先 + 单平面 HTML 减法」**：
   - `render_review.py` 与 `project_map.py` 改善四宿主默认 Markdown：分点呈现关键交接、删除 `inspect` 幻影组件提示、按 `contains` 关系输出 Mermaid `subgraph` 分组、折叠全量明细表与 `## 技术附录`、清理英文标题泄漏，同时 100% 保持 `verify_visible_output.py` 的正文哈希、卡片、动作与恢复包守恒。
   - `assets/project-map.html` 消融为单平面、无页签、无自研 `drawGraph()` SVG 路由的语义 HTML，通过 10+ 节点真实多模块载荷的 `1280/728/390px × light/dark` 自动化与实图复核；保留 `window.openai` 可选桥接并在非桥接环境提供真实剪贴板复制定位。
3. **渐进披露瘦身与四宿主心智对齐**：
   - 更新 `docs/user-guide.zh.md` 覆盖四宿主 L1/L2/L3 边界，明确 Antigravity 原生 `` `/learn` `` 仅用于项目本地工作区，不得改写 L1 受管 `01/02` 全局规则文件。
   - 精简 `src/agent_memory_sidecar/skill.py`、Scout/Bootstrap/Anchor Skill 与 `docs/specs/` 冗余说教，并将 `contracts.md` 中的重复版本号字面量交由单一真源维护。
4. **发布前新旧版本隔离对比与反事实门禁（反过拟合机制）**：
   - 凡涉及面向用户或 Agent 消费的 Skill、提示规范、渲染体验或核心行为变更，在打不可变 Release Tag 之前，须在无历史污染的隔离环境中完成：① **旧版（最近正式版）vs 候选版**在**未见真实工程**上的冷启动对比（覆盖主工作流 `inspect` + `review`）；② **普通开发反事实对照**（验证零误触发、零噪音）；③ 跨家族多模型盲评与实图复核。该门禁证明技术可行与无明显过拟合，不替代后续真实日常自然采用证据。

## 边界与不变量

- 严格遵守 `COMPATIBILITY.md` Anti-Snowball Freeze Gate：零新增 `*_vN` 契约，不制造人工演练以提前将核心旅程标为 `VERIFIED_NATURAL`。
- 严格遵守 ADR 0083：不向 Pi、Claude Code、Antigravity 扩展 L3 规则写入或竞争性 Hook。
- 不修改用户私有 Global Owner 或已发布不可变历史版本；如需找回暂停态 Scheduled 原实现，以只读方式回看 `v0.7.7`。

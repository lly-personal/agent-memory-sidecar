# ADR 0086：v3.0 同权限状态机消融与四宿主同构收敛

- 状态：Accepted（替代 [ADR 0083](archive/0083-multihost-capability-ladder.zh.md) 的非 Codex L3 阻断条款，延续 [ADR 0085](0085-v2-ablation-and-core-convergence.zh.md)）
- 日期：2026-12-04
- 决策人：用户明确授权（路线 A：第一性原理消融与四端平权同构）

## 背景与改变判断的事实

`v2.0.0`（[ADR 0085](0085-v2-ablation-and-core-convergence.zh.md)）移除了约 2.3 万行历史外围组件（Scout、Workstation Bootstrap、Engineering Contract Review 与 `AMBIENT_V4` 被动注入），但真实四端（Codex、Antigravity/T3、Pi、Claude Code）日常协作暴露了四个结构性断层：

1. **三端主动复盘与归属分流入口缺失**：删除重型 Scout 后，非 Codex 三端失去按需复盘近期本机/跨端真实会话并按“六态归属”分流沉淀的轻量入口；外部正则脚本无法覆盖 T3 原生线程（`statev2.sqlite` 大体积 WAL 须经官方 MCP 读取）与 Pi `/tree` 会话分支链。
2. **同账号威胁模型下的冗余状态机与每轮损耗**：在日常单用户同一操作系统账号（`full-access` / `approval=Never`）边界下，[THREAT_MODEL.md](../../THREAT_MODEL.md) 已明确同权进程可读写本地文件与 SQLite。7 张 SQLite 表（`memory.sqlite`）、内容寻址 `.pyz` 与 Codex 每轮 `UserPromptSubmit` 钩子并不能隔离同权越权，却锁死了其余三个主力宿主的规则演进，并带来每回合子进程启动开销。
3. **本机可编辑源与远端同步快照脑裂**：`agent-memory sync` 将绑定源覆盖为 `~/.agents/agent-memory/sources/<id>/<commit>` 只读快照后，本机可编辑规范源工作树与同步状态互相覆盖，迫使用户手工重绑。
4. **跨宿主技能分发与维护对账割裂**：三套宿主专有插件市场缓存与其余个人工程统一的 `~/.agents/skills/<lly-*> + ~/.claude/skills/<lly-*>` 正交投影不一致，且退役技能未在跨仓维护清单同步清退。

同时，上游平台能力已演进：Claude Code 官方文档已原生支持在无项目 `CLAUDE.md` 时加载仓库根 `AGENTS.md`（保留 `@AGENTS.md` 单行导入亦不重复加载），用户级全局规范仍投影至 `~/.claude/CLAUDE.md`。

## 被证伪的假设

1. **证伪“同 UID 下 SQLite `approval_consumptions` 能提供独立于会话规范的硬件级防越权”**：同一 OS 用户下，真正不可替代的确定性护栏是**跨进程排他文件锁（`lock_paths`）+ 锁内前像哈希校验（`plan_hash` / `before_sha256`）+ 单条 `1,024 B` / 整块 `8,192 B` 硬预算 + Antigravity `<= 24,000 B` 双文件切分 + Git 原子历史回滚**。
2. **证伪“预设 800 行虚荣代码量上限代表精简”**：逐模块核查证明，`file_security.py`、`instruction_sync.py`、`instruction_document.py` 与 `instructions.py` 约 3,100–3,300 行代码承载 Windows ACL 继承、符号链接/重解析点/多硬链接拦截、POSIX `dir_fd` 固定与崩溃恢复，强压虚荣行数会直接破坏真实文件系统安全边界。
3. **证伪“无锁 `os.replace` 等价于并发安全 CAS”**：双进程同基线预演后各自 `os.replace` 会静默覆盖前一次已批准修改；必须在同一把 `lock_paths()` 排他锁内重读校验前像哈希。

## 决策

1. **正式替代 ADR 0083 的单宿主写门禁，确立四宿主同构闭环**：
   - 退役 7 表 SQLite `CoreDatabase`、`authorization.py`、`runtime_hook.py`、`runtime_ledger.py`、`runtime_package.py`（`.pyz`）与 Codex 每轮 `UserPromptSubmit` / `SessionStart(compact)` 钩子；日常普通对话回合零子进程开销。
   - `agent-memory rule list | plan | apply | revoke` 对 **Codex、Pi、Claude Code、Antigravity/T3** 四端平权开放。`rule plan` 输出可读 Unified Diff、`x / 8,192 B` 水位条、被替换条款明细与确定性 `--plan-hash`；经用户在当前会话明确确认（在支持原生交互卡片的宿主如 T3 中优先使用原生确认卡片）后，`rule apply / revoke --plan-hash <sha256>` 在 `lock_paths()` 排他锁内重验前像哈希与容量门禁并原子落盘。
2. **解耦 `editable_source_root` 与远端同步快照，本机四端同写立即可用**：
   - `~/.agents/agent-memory/instruction-sync.json`（`global_instruction_sync_v2`）统一承载已接入宿主目录、各宿主 `bindings`（含 Antigravity 双文件组合摘要）与可选 `editable_source_root`（本机规范 Git 仓）。
   - 全局规则 `apply / revoke` 在同一把排他锁内同时更新 `editable_source_root/global/AGENTS.md` 与本机全部已接入宿主投影（含 Antigravity `01/02` 双文件），离线立即可用；当 `editable_source_root` 存在未提交改动或未推送提交时，`agent-memory sync` 拒绝用旧 `origin/main` 覆盖本地规则。
3. **收敛为单一四端共享按需技能 `lly-memory` 与只读会话摘要 `agent-memory digest`**：
   - 新增按需技能 `skills/lly-memory/`（平时 0 字节常驻负担），由 `agent-memory setup --apply` 以 `os.mkdir()` 保留 Windows 沙箱继承 ACL 投影至 `~/.agents/skills/lly-memory` 与 `~/.claude/skills/lly-memory`，并写出标准 `source.json` 回执与自包含 `-B -S` `scripts/agent-memory.py`。
   - 提供只读 `agent-memory digest --workspace <dir>`，严格限定在目标项目工作区边界内提取本机 Codex、Pi（沿活跃 `parentId` 分支链过滤废弃分支）、Claude Code 与 Antigravity 会话摘要并自动脱敏凭据；在 T3 内指引优先调用官方 `t3_thread_*` MCP，再按**六态归属路由**（`already_covered` / `no_persistent_owner` / 门禁脚本 / 项目 `AGENTS.md`·ADR / 按需个人技能 / 全局 `<= 8,192 B` 规则块）沉淀有效经验与已证伪反模式。
4. **安全跨机升级与历史退役保护（`setup` / `doctor`）**：
   - `setup --apply` 在清理旧版各宿主 `memory.sqlite`、`~/.codex/skills/agent-memory` 与 Codex `hooks.json` 中已登记的 Sidecar 钩子（完整保留其他用户自定义钩子）前，只读核查全部已接入宿主的 `global_instruction_binding`、未完成事务日志与未发布规则；发现未完成事务或未入源规则一律 fail-closed 阻断并保留现场。

## 仍待自然使用独立验证的边界

工程测试、跨家族清洁室盲审与隔离沙盒真机回读仅证明合约、文件安全与四端工具可达性；`lly-memory` 在日常真实任务中的自然唤起体验与跨会话规则长期采纳效果，仍按 [COMPATIBILITY.md](../../COMPATIBILITY.md) 由后续真实协作独立观测，不以工程发版冒领。

# ADR 0087: v4.0 同权限架构深层消融、语义短名主键与四端全召回收敛

- Status: accepted
- Date: 2026-12-07
- Supersedes: [ADR 0086](0086-v3-four-host-isomorphic-convergence.zh.md)（延续四宿主同构与零 SQLite 方向，消融其未彻底切换的多租户防御、双日志、哈希主键与采集盲区）
- Related: [ADR 0085](0085-v2-ablation-and-core-convergence.zh.md)、[L1 公理](../specs/axioms.md)、[L2 拓扑](../specs/topology.md)、[L3 接口](../specs/interface.md)、[COMPATIBILITY.md](../../COMPATIBILITY.md)

## 背景与取证事实

对 `v3.0.0` 进行全仓代码盘点、本机真实四宿主取证及外部工程范式调研后，确认以下客观事实：

1. **防御过拟合未随威胁模型切换完成消融**：`v3.0.0` 非测试 Python 源码达 `8,881` 行（核心包 `6,974` 行 + 脚本与安装器 `1,907` 行），其中 `file_security.py`（929 行 Win32 `ctypes` ACL / POSIX `dir_fd` 链表）、`rule_journal.py`（401 行第二套目录 WAL）、`instruction_sync.py`（1,078 行全量远端 `git clone` 残留缓存与 300 行 `os.link` 退订）、`codex_integration.py` + `legacy_store.py`（1,175 行 pre-v3 兼容包袱）与 `skill.py`（424 行重复 `SKILL.md` 字符串）在单机同 UID 边界下构成了显著维护阻力。
2. **规则主键与确认仪式制造日常绕行**：`rule_<12hex>` 由规则内容哈希派生，导致改一字即断宪章引用（如全局宪章 `§4` 指向 `rule_c049db4d81a4`）；全文 `source_file_sha256` 校验在编辑宪章时误拦规则修改；7 字段 JSON（`scope`/`instruction_target` 重复、`why`/`evidence` 填完即弃）与 64 位 `--plan-hash` 抄写导致用户长期绕开 CLI 直接手改 Git。
3. **复盘扫描在本机真实数据上大面积失明**：`session_digest.py` 硬编码 `~/.gemini/antigravity/brain` 漏掉 T3/ACP 真实脑目录（`0 / 247`），且未解包 `transcript_full.jsonl` 的 `<user_request>` 与 `PLANNER_RESPONSE.response`；Pi 先截断 `120` 条再过滤工作区导致漏检超半数；路径前缀匹配漏掉 Git Worktree；系统引导模板挤占摘录窗口。

## 决策

### 1. 同 UID 极简安全内核（`fs_safe.py`）
以 `~150` 行跨平台标准库模块替代 `file_security.py` + `rule_journal.py` + `identity.py`：保留同目录临时文件 `fsync` + `os.replace` 原子替换、`lstat` 拒绝符号链接/重解析点写穿、单一文件排他锁（`~/.agents/agent-memory/agent-memory.lock`）、`os.mkdir()` Windows 继承 ACL 及密文正则拦截；删除 Win32 `ctypes` SDDL、双份目录 WAL 与 10+ 残留锁文件。

### 2. 稳定语义短名主键与低阻确认流（`rules.py`）
- 规则主键升级为可读且编辑稳定的语义短名（`^[a-z0-9][a-z0-9_-]{1,63}$`，如 `cleanup-refusal`），编辑条款不改 ID、不断宪章引用；**100% 向后兼容读取、更新与撤销既有 `rule_<12hex>` 条目**。
- 支持直接 CLI 参数（`--id --when --do --skip --scope`）或精简 JSON，同时向后兼容 7 字段 JSON；`rule plan` 采用**受管块分区哈希**（改宪章不误锁规则）；`rule apply` / `rule revoke` 与 `sync --apply` 允许在确认 Diff 后直接 `--yes` 执行，保留可选 `--plan-hash` 严格核验。
- 新增只读 `agent-memory audit`：检查宪章/规则容量水位、Antigravity 双分片余量、宪章引用悬空与旧编号列表、条款重叠及应下沉按需 Skill 的候选。

### 3. 零克隆同步与轻量化发布（`sync.py` + `scripts/`）
- 同步改用 `git fetch` + `git show` 零工作树克隆读取（远端无本地签出时仅维护单一精简 bare 缓存），采用 `source / last_applied / target` 三态哈希防覆盖，平滑读取既有 `instruction-sync.json`（`global_instruction_sync_v2`），原地原子退订 Claude/Antigravity。
- 退役 pre-v3 SQLite/Hook 迁移代码（历史迁移封存在不可变 `v3.0.0` 标签）；`pyproject.toml` 直接映射 `skills/lly-memory/` 为包数据，消除 `SKILL.md` 双份拷贝。
- 精简发版脚本：保留 `build_release_artifacts.py`（输出确定性 wheel/sdist + `release-manifest.json` + `SHA256SUMS`）、`sync_release_versions.py`、`check_doc_links.py` 与冷启动 `install.py`，删除 829 行 `publish_release.py` 与 `verify_release_sandbox.py` 冗余仪式。

### 4. Git 公共根四端全召回复盘（`digest.py`）
按 `git rev-parse --git-common-dir` 聚合主仓与全部 Worktree；接入已登记 Antigravity T3/CLI 真实目录并正确解析 `transcript_full.jsonl` / `PLANNER_RESPONSE.response`；Pi 与 Claude 改为先按工作区目录直滤再按时间截断；剥离 `<t3_code_instructions>` 与技能注入模板噪音后再做凭据脱敏与摘要截断。

## 不变量与后果

- 保留全部真实护栏：原子替换、拒软链写穿、单排他锁、三态漂移防覆盖、`1,024 B` / `8,192 B` 规则预算、Antigravity 单文件 `<= 24,000 B` 双分片、`AGENTS.override.md` 屏蔽检测与密文拒写。
- 非测试 Python 源码由 `8,881` 行收敛至约 `3,200` 行（核心包由 `6,974` 行降至约 `2,600` 行，模块数由 `17` 降至 `6` 核心模块，整体精简约 `64%`）；历史 `< v3.0.0` 数据库用户须先经不可变 `v3.0.0` 升级。
- `COMPATIBILITY.md` 防雪球门禁状态维持诚实记录：工程验收、发布安装与日常自然采用分层取证。

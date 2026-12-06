# Agent Memory L2 系统拓扑（v4.0）

- Status: active
- Owner layer: project_docs
- Applies when: 判断组件职责、数据流、最小状态文件、四宿主同构边界或公开分发拓扑。
- Avoid when: 只需查具体命令、字段或错误码；直接读 [L3 接口规范](interface.md)。
- Last verified: 2026-12-07
- Evidence: [L1 公理](axioms.md)、[v2.0 ADR](../decisions/0085-v2-ablation-and-core-convergence.zh.md)、[v3.0 ADR](../decisions/0086-v3-four-host-isomorphic-convergence.zh.md)、[v4.0 ADR](../decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)

## 核心拓扑

```mermaid
flowchart LR
    U["用户显式请求（复盘 / 审计 / 改规则 / 同步）"] --> M["单一真源技能 lly-memory"]
    M --> D["digest（Git 公共根 + 四端全召回 + 去噪脱敏）"]
    M --> A["audit（容量 / 引用 / 重叠 / 下沉巡检）"]
    D --> R6["六态归属分流 -> 原 Owner"]
    M --> P["rule plan（分区哈希 + Unified Diff + 8 KiB 水位）"]
    P --> C["用户审查 Diff 并一次确认"]
    C --> W["rules + fs_safe（单排他锁 + 原子替换 + 24 KB 红线）"]
    W --> PA["项目 AGENTS.md"]
    W --> GS["本机可编辑源 global/AGENTS.md"]
    W --> H4["本机四宿主投影（Codex / Pi / Claude / Antigravity 01+02）"]
    GS -.->|"Git push + 他机 sync（git fetch/show 零克隆）"| H4
```

## 精简模块职责（Core 6 模块）

| 模块 | 唯一职责 | 不负责 |
| --- | --- | --- |
| `fs_safe.py` | 同目录原子写入、`lstat` 拒软链写穿、单文件排他锁、密文检测/脱敏、宿主默认路径发现 | Win32 `ctypes` SDDL、多目录锁池或双份目录 WAL |
| `rules.py` | 语义短名（兼容旧 `rule_<12hex>`）解析与渲染、受管块分区 Diff 预演、加锁原子落盘与四端联动、`audit` 防膨胀巡检 | SQLite 事件库、自动 Git push 或静默丢弃被替换边界 |
| `sync.py` | `git fetch`/`git show` 零克隆读取 `global/AGENTS.md`、三态哈希漂移保护、四宿主物化（含 Antigravity `01+02` 双分片）与原地退订 | 残留历史 `sources/` 克隆或覆盖未提交/未推送本地源 |
| `digest.py` | 按 Git 公共根聚合主仓与全部 Worktree，扫描 Codex/Pi/Claude/Antigravity（含 T3 `transcript_full.jsonl`）并剥离模板噪音与凭据 | 直连 T3 `statev2.sqlite` 或持久化原始对话副本 |
| `setup.py` | 将单一真源 `skills/lly-memory/` 安装至 `~/.agents/skills/lly-memory` 与 `~/.claude/skills/lly-memory`（`os.mkdir()` 继承 ACL）、清理旧 v3 冗余缓存并执行零子进程 `doctor` 体检 | 维护 pre-v3 SQLite 迁移代码（历史用户经不可变 `v3.0.0` 过渡） |
| `cli.py` | 统一 CLI 入口（`sync` / `rule` / `audit` / `digest` / `setup` / `doctor`）与 `agent_memory_result_v1` JSON / `--format human` 输出 | 业务逻辑或状态存储 |

## 四宿主同构能力矩阵（v4.0）

| 能力面 | Codex | Pi | Claude Code | Antigravity / T3 |
| --- | --- | --- | --- | --- |
| **全局规范投影** | `~/.codex/AGENTS.md` | `~/.pi/agent/AGENTS.md` | 显式接入 `~/.claude/CLAUDE.md` | 显式接入 `config/rules/01-global-charter.md` + `02-confirmed-rules.md`（单文件 `<= 24,000 B`） |
| **技能投影路径** | `~/.agents/skills/lly-memory` | `~/.agents/skills/lly-memory` | `~/.claude/skills/lly-memory` | `~/.agents/skills/lly-memory` |
| **跨端复盘召回** | `digest`（含 Worktree） | `digest`（按仓直滤 + `/tree` 活跃链） | `digest`（按仓直滤） | 原生 `t3_thread_*` MCP + `digest`（T3/CLI 真实脑目录） |
| **规则演进与审计** | `rule` + `audit` | `rule` + `audit` | `rule` + `audit` | `rule` + `audit`（含 `<= 24 KB` 双分片门禁） |

## 最小状态与公开分发拓扑

- 状态仅存于 `~/.agents/agent-memory/instruction-sync.json`（平滑兼容读取 v3 `global_instruction_sync_v2`）与单文件锁 `agent-memory.lock`；无本地克隆时远端同步仅维护单一精简 bare 缓存 `origin-cache.git`。
- `pyproject.toml` 直接将 `skills/lly-memory/` 映射为包内资源，wheel/sdist 即携带单一真源技能；Tag CI（`release-artifacts.yml`）经 `scripts/build_release_artifacts.py` 生成 wheel/sdist + `release-manifest.json` + `SHA256SUMS` 并附带 provenance attestation，发布为不可变 GitHub Release，供冷启动薄安装器 `plugins/.../install.py` 校验消费。

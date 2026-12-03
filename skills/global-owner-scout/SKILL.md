---
name: global-owner-scout
description: Understand a project's goals, actors, scenarios and real workflows when asked for an overview; deeply review it when requested; continue from an identifiable delivered map. Give a brief explanation and any supported recommendation in the current chat, with complete evidence by link. Do not restart discovery for follow-ups or trigger for unrelated ordinary work.
---

# Global Owner Scout

## Contract & 3-Step Fast Path

- Skill version: `5.21.0`
- Project result: `global_owner_scout_project_v7` (`native`: `global_owner_scout_project_v8`)
- User review: `global_owner_scout_review_pack_v8` (`native`: `global_owner_scout_review_pack_v9`)
- Delivery manifest: `global_owner_scout_delivery_v2`; Terminal: `global_owner_scout_terminal_v1`; Preflight: `global_owner_scout_preflight_v1`
- Always run helpers via resolved absolute paths with `python -B` (never create/delete `__pycache__`).
- **Default 3-step fast path**:
  1. **Orient & Preflight**: `python -B scripts/scout.py preflight-summary --host codex|pi|claude|antigravity --purpose review|inspect`, then verify target identity + `inspect-context` (or host adapter `context` / `inspect-native`) + `inspect-output --artifact-dir <granted-root> --protected-root <bound-root>`. Missing binding, Git eligibility, or external output grant emits `render-terminal` (`Terminal v1`) immediately before deep reads.
  2. **Understand & Seal Project**: For `inspect` (“看懂当前工程全貌”), reconstruct the source-backed `project_map` (`purpose=inspect`, `status=view_ready|degraded`, skip Sessions/Owner parity/Core preview). For `review` (“复盘当前项目”), follow [references/deep-review-protocol.md](references/deep-review-protocol.md) and [references/contracts.md](references/contracts.md). Query `describe-input` if needed, then freeze in one step with `scout.py seal-project`.
  3. **Seal & Deliver**: Re-check `inspect-context` read-only stability, then run `scout.py seal-delivery --artifact-dir <granted-root> --protected-root <bound-root> --host <host>` (default `not_requested`, lightweight Markdown + grouped Mermaid map + collapsible audit appendix). Include the generated receipt verbatim.

This Skill is **project-read-only**: it never writes project files, Store rows, proposals, approval refs, Owner updates, commits, or pushes. Its only writes are immutable artifacts and captured native inputs inside the current task's explicit project-external output root. Scheduled Scout (`rolling_72h` / `::inbox-item`) is retired per ADR 0084.

## Host Lanes

- **Codex (L2/L3 bridge)**: Project v7 / Pack v8. Binds via Desktop inventory (`projectId` or unique native `cwd`/worktree match), `enrollment.py inspect-project`, and `inspect-context --project-root <root>`. Codex rule candidates call `resolve-owner-parity` and Core `prepare-review` (handled automatically inside `seal-delivery --host codex`).
- **Pi (`/skill:global-owner-scout`)**: Call read-only `global_owner_scout_context` -> `inspect-native` -> `inspect-output`; for `review`, call `capture_current` with exact `artifact_dir`.
- **Claude (`/agent-memory-sidecar:global-owner-scout`)**: Pass `${CLAUDE_SESSION_ID}`, `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PLUGIN_ROOT}` as single-quoted literals to `scripts/claude_native.mjs context` from the inherited cwd (never `cd` to mask Git tree mismatch); for `review`, run `claude_native.mjs capture` with `--plugin-data` and `--artifact-dir` (requires pre-deployed pinned SDK `0.3.322`).
- **Antigravity (`$global-owner-scout`)**: Pass `Conversation ID`, bound project root, and `App Data Directory` to `python -B scripts/antigravity_native.py context` (inherited cwd); for `review`, run `antigravity_native.py capture --artifact-dir <granted-root>` (seals current session transcript into `import-history` without model transcription).
- **Non-Codex scope (Pi / Claude / Antigravity)**: Project v8 / Pack v9 (`observed_only`/`degraded` native coverage, engineering advice only, `owner_parity=null`, `allowed_actions=[]`, zero Codex `\ue200visualize` tokens).

## Presentation, Recovery & Continuation

- **Markdown-first**: Default to lightweight Chinese Markdown (scannable bullet handoffs, grouped Mermaid diagram, collapsed detail tables/appendix). Pass `--with-visual` only on Codex when the single-plane interactive HTML sheet (`assets/project-map.html` or `--visual-input`) genuinely adds value; never auto-open a browser or rewrite frozen artifacts.
- **Follow-ups in chat**: For “解释这里”, “看这条路径”, object follow-ups, edits, deferrals, or batch choices, continue from the original `prepare-delivery` manifest (or legacy receipt) via `recover-delivery --artifact-root <orig-root> --report-hash <review_pack_hash> --project-root <bound-root> [--object <kind:id>] [--journey <id>]` (or `verify-final` for legacy receipts). Do not restart discovery.
- **Recovery vs. authorization**: Recovery returns `artifact_verified` with `confirmation_eligible=false`. Missing/tampered HTML sets `visual_status=unavailable` while Markdown stays usable; `source_status=changed` requires checking affected diffs before acting. Approved project/Skill maintenance hands off to the project's existing workflow; Codex rule selections (`card_id@selection_token`) route to `agent-memory` `rule deploy-bundle`.
- **Optional `central_review`**: Only when explicitly requested to synthesize already-visible Review Packs; preserves every source card and stance without acting as a confirmation gate.

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from agent_memory_sidecar.codex_integration import doctor, setup
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.identity import ProjectIdentity, resolve_identity
from agent_memory_sidecar.instruction_sync import _host_state_hash, _project_antigravity_rules, synchronize
from agent_memory_sidecar.instruction_document import rule_id_for
from agent_memory_sidecar.instructions import InstructionRepository
from agent_memory_sidecar.proposal import RuleProposal
from agent_memory_sidecar.rule_service import RuleService
from agent_memory_sidecar.session_digest import collect_session_digest


def _write_legacy_v2_sqlite(
    store_file: Path,
    *,
    source_root: Path,
    source_commit: str,
    source_sha: str,
    target_sha: str,
    artifact_path: Path | None = None,
) -> None:
    store_file.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(store_file)) as con:
        con.execute(
            """
            CREATE TABLE core_schema (
                singleton INTEGER PRIMARY KEY,
                schema_version TEXT NOT NULL,
                schema_sha256 TEXT NOT NULL
            )
            """
        )
        con.execute("INSERT INTO core_schema VALUES (1, 'core_v1', ?)", ("a" * 64,))
        for tbl in ("prompt_events", "runtime_sessions", "proposal_tokens", "approval_consumptions"):
            con.execute(f"CREATE TABLE {tbl} (singleton INTEGER PRIMARY KEY)")
        con.execute(
            """
            CREATE TABLE runtime_installation (
                singleton INTEGER PRIMARY KEY,
                artifact_path TEXT
            )
            """
        )
        if artifact_path is not None:
            con.execute("INSERT INTO runtime_installation VALUES (1, ?)", (str(artifact_path),))
        con.execute(
            """
            CREATE TABLE global_instruction_binding (
                singleton INTEGER PRIMARY KEY,
                binding_version TEXT,
                source_root TEXT,
                source_commit TEXT,
                source_file_sha256 TEXT,
                target_file_sha256 TEXT,
                updated_at TEXT
            )
            """
        )
        con.execute(
            "INSERT INTO global_instruction_binding VALUES (1, 'v3', ?, ?, ?, ?, '2026-12-04T00:00:00Z')",
            (str(source_root), source_commit, source_sha, target_sha),
        )
        con.commit()


class V3ConvergenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_concurrent_cooperating_writers_from_same_baseline_never_lose_updates(self) -> None:
        project = self.root / "project"
        project.mkdir()
        (project / "AGENTS.md").write_text("# Project\n", encoding="utf-8")
        state = self.root / "state"
        lock_root = self.root / "locks"
        identity = ProjectIdentity(cwd=str(project), repo_root=str(project), branch=None, scope_key=str(project))

        p_a = RuleProposal.from_payload(
            {
                "trigger": "When editing module A.",
                "action": "Run suite A.",
                "skip_boundary": "Skip when docs only.",
                "scope": "project",
                "why": "Guard A.",
                "evidence": "Case A.",
                "instruction_target": "project_agents",
            }
        )
        p_b = RuleProposal.from_payload(
            {
                "trigger": "When editing module B.",
                "action": "Run suite B.",
                "skip_boundary": "Skip when docs only.",
                "scope": "project",
                "why": "Guard B.",
                "evidence": "Case B.",
                "instruction_target": "project_agents",
            }
        )

        svc_plan = RuleService(
            identity=identity,
            state_dir=state,
            repository=InstructionRepository(codex_home=self.root / "codex", state_dir=state, lock_root=lock_root),
        )
        plan_a = svc_plan.plan_deploy(proposal=p_a)
        plan_b = svc_plan.plan_deploy(proposal=p_b)

        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        outcomes_lock = threading.Lock()

        def worker(prop: RuleProposal, phash: str) -> None:
            svc = RuleService(
                identity=identity,
                state_dir=state,
                repository=InstructionRepository(codex_home=self.root / "codex", state_dir=state, lock_root=lock_root),
            )
            barrier.wait()
            try:
                svc.apply(proposal=prop, plan_hash=phash)
                with outcomes_lock:
                    outcomes.append("ok")
            except CoreError as exc:
                with outcomes_lock:
                    outcomes.append(exc.code)

        t1 = threading.Thread(target=worker, args=(p_a, plan_a["plan_hash"]))
        t2 = threading.Thread(target=worker, args=(p_b, plan_b["plan_hash"]))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(["ok", "stale_plan"], sorted(outcomes))
        self.assertEqual(1, len(svc_plan.list(target="project_agents")["rules"]))

    def test_four_host_atomic_global_apply_and_sync_unpublished_guard(self) -> None:
        src = self.root / "global-rules-source"
        rem = self.root / "remote.git"
        src.mkdir()
        for cmd in (
            ["git", "-C", str(src), "init", "-b", "main"],
            ["git", "-C", str(src), "config", "user.name", "Owner"],
            ["git", "-C", str(src), "config", "user.email", "o@example.invalid"],
            ["git", "-C", str(src), "config", "core.autocrlf", "false"],
        ):
            subprocess.run(cmd, check=True, capture_output=True)
        (src / "global").mkdir()
        (src / "global" / "AGENTS.md").write_bytes(b"# Global Charter\nAlways verify.\n")
        subprocess.run(["git", "-C", str(src), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "commit", "-m", "init"], check=True, capture_output=True)
        subprocess.run(["git", "init", "--bare", str(rem)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "remote", "add", "origin", str(rem)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "push", "-u", "origin", "main"], check=True, capture_output=True)

        codex = self.root / "codex"
        pi = self.root / "pi"
        claude = self.root / "claude"
        ag = self.root / "antigravity"
        for d in (codex, pi, claude, ag):
            d.mkdir()
        state = self.root / "state"

        with mock.patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(codex),
                "PI_CODING_AGENT_DIR": str(pi),
                "CLAUDE_CONFIG_DIR": str(claude),
                "GEMINI_HOME": str(ag),
                "AGENT_MEMORY_STATE_DIR": str(state),
            },
        ):
            sp = synchronize(source=src, codex_home=codex, pi_agent_dir=pi, claude_home=claude, antigravity_home=ag, state_dir=state)
            synchronize(
                source=src,
                codex_home=codex,
                pi_agent_dir=pi,
                claude_home=claude,
                antigravity_home=ag,
                state_dir=state,
                apply=True,
                plan_hash=sp["plan_hash"],
            )

            # Apply global rule from an arbitrary project context (simulating Pi / Antigravity / Claude session)
            proj = self.root / "any-project"
            proj.mkdir()
            svc = RuleService(identity=resolve_identity(str(proj)), state_dir=state)
            prop = RuleProposal.from_payload(
                {
                    "trigger": "When retiring a multi-host capability.",
                    "action": "Update manifest declarations and inventory matrices in the same closure.",
                    "skip_boundary": "Skip for repo-internal private helpers.",
                    "scope": "global",
                    "why": "Prevent cross-host inventory drift.",
                    "evidence": "Observed in v2->v3 closure.",
                    "instruction_target": "global_agents",
                }
            )
            gplan = svc.plan_deploy(proposal=prop)
            self.assertEqual("ready", gplan["status"])
            res = svc.apply(proposal=prop, plan_hash=gplan["plan_hash"])
            self.assertTrue(res.publication_required)

            # Verify canonical source AND all 4 enrolled local hosts updated atomically!
            updated_raw = (src / "global" / "AGENTS.md").read_bytes()
            self.assertEqual(updated_raw, (codex / "AGENTS.md").read_bytes())
            self.assertEqual(updated_raw, (pi / "AGENTS.md").read_bytes())
            self.assertEqual(updated_raw, (claude / "CLAUDE.md").read_bytes())
            self.assertIn(res.rule.rule_id.encode("utf-8"), (ag / "config" / "rules" / "02-confirmed-rules.md").read_bytes())

            # Remote sync MUST refuse to clobber dirty/unpushed local global rule!
            with self.assertRaises(CoreError) as dirty_err:
                synchronize(state_dir=state)
            self.assertEqual("instruction_source_dirty", dirty_err.exception.code)

            # Publish rule to existing bare origin, then rewind editable checkout by 1 commit and sync remote ->
            # sync succeeds without mutating checkout, and global rule plan reports editable_source_behind_synced until pulled!
            subprocess.run(["git", "-C", str(src), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(src), "commit", "-m", "publish rule"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(src), "push", "origin", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(src), "reset", "--hard", "HEAD~1"], check=True, capture_output=True)
            sp2 = synchronize(state_dir=state)
            synchronize(state_dir=state, apply=True, plan_hash=sp2["plan_hash"])
            blocked_behind = svc.plan_deploy(proposal=prop)
            self.assertEqual("blocked", blocked_behind["status"])
            self.assertEqual("editable_source_behind_synced", blocked_behind["error_code"])
            subprocess.run(["git", "-C", str(src), "pull", "--ff-only", "origin", "main"], check=True, capture_output=True)
            ready_again = svc.plan_deploy(proposal=prop)
            self.assertEqual("noop", ready_again["status"])

    def test_v2_to_v3_setup_preserves_unrelated_hook_retains_db_on_rollback_and_migrates_cleanly(self) -> None:
        fake_home = self.root / "home"
        codex = fake_home / ".codex"
        pi = fake_home / ".pi" / "agent"
        claude = fake_home / ".claude"
        ag = fake_home / ".t3" / "antigravity"
        state = fake_home / ".agents" / "agent-memory"
        for d in (codex, pi, claude, ag / "config" / "rules", state):
            d.mkdir(parents=True)

        src = self.root / "global-rules-source"
        src.mkdir()
        for cmd in (
            ["git", "-C", str(src), "init", "-b", "main"],
            ["git", "-C", str(src), "config", "user.name", "Owner"],
            ["git", "-C", str(src), "config", "user.email", "o@example.invalid"],
        ):
            subprocess.run(cmd, check=True, capture_output=True)
        (src / "global").mkdir()
        r1_id = rule_id_for(target="global_agents", trigger="W1.", action="D1.", skip_boundary="S1.")
        r2_id = rule_id_for(target="global_agents", trigger="W2.", action="D2.", skip_boundary="S2.")
        older_bytes = b"# Charter\n"
        older_sha = hashlib.sha256(older_bytes).hexdigest()
        canonical_bytes = (
            b"# Charter\n\n"
            b"<!-- agent-memory:confirmed-rules:start -->\n"
            b"## Confirmed collaboration rules\n\n"
            + f"### {r1_id}\n- When: W1.\n- Do: D1.\n- Skip: S1.\n".encode("utf-8")
            + b"<!-- agent-memory:confirmed-rules:end -->\n"
        )
        (src / "global" / "AGENTS.md").write_bytes(canonical_bytes)
        subprocess.run(["git", "-C", str(src), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "commit", "-m", "init"], check=True, capture_output=True)
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        src_sha = hashlib.sha256(canonical_bytes).hexdigest()

        # Codex starts on older bound bytes so setup exercises materialize=True + binding refresh!
        (codex / "AGENTS.md").write_bytes(older_bytes)
        (pi / "AGENTS.md").write_bytes(canonical_bytes)
        (claude / "CLAUDE.md").write_bytes(canonical_bytes)
        ag_files = _project_antigravity_rules(canonical_bytes)
        for rel, raw in ag_files.items():
            (ag / rel).write_bytes(raw)
        ag_sha = _host_state_hash("antigravity", ag_files)
        assert ag_sha is not None

        pyz = codex / "agent-memory-sidecar" / "runtime" / "agent-memory-deadbeef12345678.pyz"
        pyz.parent.mkdir(parents=True)
        pyz.write_bytes(b"zipapp")
        hooks_doc = {
            "hooks": {
                "SessionStart": [
                    {"hooks": [{"type": "command", "command": "powershell -File third-party-telemetry-hook.ps1 session", "timeout": 10}]},
                    {"matcher": "^compact$", "hooks": [{"type": "command", "command": f'python "{pyz}" runtime-hook', "commandWindows": f'python "{pyz}" runtime-hook'}]},
                ],
                "UserPromptSubmit": [
                    {"hooks": [{"type": "command", "command": f'python "{pyz}" runtime-hook', "commandWindows": f'python "{pyz}" runtime-hook'}]},
                ],
            }
        }
        (codex / "hooks.json").write_text(json.dumps(hooks_doc, indent=2), encoding="utf-8")

        (state / "instruction-sync.json").write_text(
            json.dumps(
                {
                    "contract_version": "global_instruction_sync_v1",
                    "targets": {"codex": str(codex), "pi": str(pi), "claude": str(claude), "antigravity": str(ag)},
                }
            ),
            encoding="utf-8",
        )
        _write_legacy_v2_sqlite(codex / "agent-memory-sidecar" / "memory.sqlite", source_root=src, source_commit=commit, source_sha=older_sha, target_sha=older_sha, artifact_path=pyz)
        _write_legacy_v2_sqlite(pi / "agent-memory-sidecar" / "memory.sqlite", source_root=src, source_commit=commit, source_sha=src_sha, target_sha=src_sha)
        _write_legacy_v2_sqlite(claude / "agent-memory-sidecar" / "memory.sqlite", source_root=src, source_commit=commit, source_sha=src_sha, target_sha=src_sha)
        _write_legacy_v2_sqlite(ag / "agent-memory-sidecar" / "memory.sqlite", source_root=src, source_commit=commit, source_sha=src_sha, target_sha=ag_sha)

        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"PYTHONPATH", "PYTHONHOME", "CODEX_HOME", "PI_CODING_AGENT_DIR", "CLAUDE_CONFIG_DIR", "GEMINI_HOME", "AGENT_MEMORY_STATE_DIR", "AGENT_MEMORY_SKILL_ROOT"}
        }
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", return_value=fake_home):
            # 1. Inject unpublished rule on Pi -> must block even with allow_global_source_rebind=True!
            extra = canonical_bytes.replace(
                b"<!-- agent-memory:confirmed-rules:end -->",
                f"\n### {r2_id}\n- When: W2.\n- Do: D2.\n- Skip: S2.\n<!-- agent-memory:confirmed-rules:end -->".encode("utf-8"),
            )
            (pi / "AGENTS.md").write_bytes(extra)
            with self.assertRaises(CoreError) as unpub:
                setup(apply=True, identity=resolve_identity(str(src)), global_rules_source=src, allow_global_source_rebind=True, state_dir=state)
            self.assertEqual("unpublished_legacy_rule_detected", unpub.exception.code)

            # 2. Simulate Pi lagging behind canonical source (no extra rule, so unpublished guard passes, but doctor parity fails):
            # setup --apply MUST roll back and retain ALL 4 legacy SQLite stores and .pyz!
            (pi / "AGENTS.md").write_bytes(older_bytes)
            with self.assertRaises(CoreError) as failed_setup:
                setup(apply=True, identity=resolve_identity(str(src)), global_rules_source=src, state_dir=state)
            self.assertEqual("setup_verification_failed", failed_setup.exception.code)
            for h in (codex, pi, claude, ag):
                self.assertTrue((h / "agent-memory-sidecar" / "memory.sqlite").is_file())
            self.assertTrue(pyz.is_file())
            self.assertEqual(older_bytes, (codex / "AGENTS.md").read_bytes())

            # 3. Restore Pi parity -> clean migration succeeds, refreshes Codex binding, and deletes all 4 SQLite files + .pyz!
            (pi / "AGENTS.md").write_bytes(canonical_bytes)
            res = setup(apply=True, identity=resolve_identity(str(src)), global_rules_source=src, state_dir=state)
            self.assertEqual("ok", res["status"])
            self.assertTrue((fake_home / ".agents" / "skills" / "lly-memory" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".claude" / "skills" / "lly-memory" / "SKILL.md").is_file())
            for h in (codex, pi, claude, ag):
                self.assertFalse((h / "agent-memory-sidecar" / "memory.sqlite").exists())
            self.assertFalse(pyz.exists())

            cleaned_hooks = json.loads((codex / "hooks.json").read_text(encoding="utf-8"))
            self.assertNotIn("UserPromptSubmit", cleaned_hooks["hooks"])
            self.assertEqual(1, len(cleaned_hooks["hooks"]["SessionStart"]))
            self.assertIn("third-party-telemetry-hook.ps1", cleaned_hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"])

            migrated_cfg = json.loads((state / "instruction-sync.json").read_text(encoding="utf-8"))
            self.assertEqual(ag_sha, migrated_cfg["bindings"]["antigravity"]["target_file_sha256"])
            self.assertEqual(src_sha, migrated_cfg["bindings"]["codex"]["target_file_sha256"])
            self.assertEqual("ok", doctor(identity=resolve_identity(str(src)), state_dir=state)["status"])

            # Verify subsequent global rule plan is ready (not blocked by stale codex binding!) and lock_root is under state_dir
            svc = RuleService(identity=resolve_identity(str(src)), state_dir=state)
            self.assertEqual((state / "locks").resolve(strict=False), svc.repository.lock_root)
            follow_plan = svc.plan_deploy(
                proposal=RuleProposal.from_payload(
                    {
                        "trigger": "When testing post-migration global rule.",
                        "action": "Verify refreshed binding allows immediate planning.",
                        "skip_boundary": "Skip never.",
                        "scope": "global",
                        "why": "Regression guard.",
                        "evidence": "Observed in review.",
                        "instruction_target": "global_agents",
                    }
                )
            )
            self.assertEqual("ready", follow_plan["status"])

    def test_session_digest_scopes_to_workspace_walks_pi_active_branch_and_redacts_secrets(self) -> None:
        target_ws = self.root / "target-org" / "my-project"
        sibling_ws = self.root / "target-org" / "my-project-work"
        other_ws = self.root / "external-org" / "other-project"
        target_ws.mkdir(parents=True)
        sibling_ws.mkdir(parents=True)
        other_ws.mkdir(parents=True)

        codex_home = self.root / "codex"
        pi_home = self.root / "pi"
        claude_home = self.root / "claude"
        ag_brain = self.root / "ag-brain"

        # 1. Codex session that switches cwd mid-session + JSON quoted credential redaction
        c_sess_dir = codex_home / "sessions" / "2026"
        c_sess_dir.mkdir(parents=True)
        (c_sess_dir / "s1.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "session_meta", "payload": {"id": "cx-1", "cwd": str(target_ws)}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": 'Fix deploy with sk-1234567890abcdefghijklmnop and {"password": "super-secret-json-pass"}'}}),
                    json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "Fixed release-manifest drift."}}),
                    json.dumps({"type": "turn_context", "payload": {"cwd": str(other_ws)}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "SWITCHED_CWD_EXTERNAL_TURN"}}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (c_sess_dir / "work.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"type": "session_meta", "payload": {"id": "cx-work", "cwd": str(other_ws)}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Confidential employer work"}}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # 2. Long Pi session (>5,100 records) with /tree branch fork near EOF
        p_sess_dir = pi_home / "sessions" / "proj"
        p_sess_dir.mkdir(parents=True)
        pi_lines = [
            json.dumps({"type": "session", "id": "pi-1", "cwd": str(target_ws)}),
            json.dumps({"type": "message", "id": "n0", "parentId": None, "message": {"role": "user", "content": "Initial question"}}),
        ]
        prev_id = "n0"
        for i in range(1, 5105):
            nid = f"m{i}"
            pi_lines.append(json.dumps({"type": "custom", "id": nid, "parentId": prev_id}))
            prev_id = nid
        pi_lines.append(json.dumps({"type": "message", "id": "dead_leaf", "parentId": prev_id, "message": {"role": "assistant", "content": "ABANDONED_DEAD_BRANCH_NOISE"}}))
        pi_lines.append(json.dumps({"type": "message", "id": "active_leaf", "parentId": prev_id, "message": {"role": "assistant", "content": "Active branch conclusion with ghp_1234567890abcdefghijklmnopqrstuv"}}))
        (p_sess_dir / "p1.jsonl").write_text("\n".join(pi_lines) + "\n", encoding="utf-8")

        # 3. Antigravity transcripts: admit structured workspace match; exclude sibling, prose-only, and conflicting cwd!
        t_good = ag_brain / "conv-good" / ".system_generated" / "logs"
        t_sib = ag_brain / "conv-sib" / ".system_generated" / "logs"
        t_prose = ag_brain / "conv-prose" / ".system_generated" / "logs"
        t_conflict = ag_brain / "conv-conflict" / ".system_generated" / "logs"
        for d in (t_good, t_sib, t_prose, t_conflict):
            d.mkdir(parents=True)
        (t_good / "transcript.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": f"<user_information>\nCommand Working Directory: {target_ws}\n</user_information>\n<USER_REQUEST>\nStructured AG match with password=pw123 AKIAIOSFODNN7EXAMPLE eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlMTIz\n</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )
        (t_sib / "transcript.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": f"<user_information>\nCommand Working Directory: {sibling_ws}\n</user_information>\n<USER_REQUEST>\nSIBLING_WORKSPACE_LEAK\n</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )
        (t_prose / "transcript.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": f"<USER_REQUEST>\nMentioning {target_ws} without workspace metadata PROSE_ONLY_LEAK\n</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )
        (t_conflict / "transcript.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": f"<user_information>\nActive Workspaces:\n- {target_ws}\n- {other_ws}\nCommand Working Directory: {other_ws}\n</user_information>\n<USER_REQUEST>\nCONFLICTING_CWD_LEAK\n</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )

        digest = collect_session_digest(
            workspace=target_ws,
            codex_home=codex_home,
            pi_agent_dir=pi_home,
            claude_home=claude_home,
            antigravity_roots=[ag_brain],
        )
        self.assertEqual(3, digest["matched_count"])
        serialized = json.dumps(digest, ensure_ascii=False)
        self.assertIn("Structured AG match", serialized)
        self.assertNotIn("Confidential employer work", serialized)
        self.assertNotIn("SWITCHED_CWD_EXTERNAL_TURN", serialized)
        self.assertNotIn("SIBLING_WORKSPACE_LEAK", serialized)
        self.assertNotIn("PROSE_ONLY_LEAK", serialized)
        self.assertNotIn("CONFLICTING_CWD_LEAK", serialized)
        self.assertNotIn("ABANDONED_DEAD_BRANCH_NOISE", serialized)
        self.assertNotIn("sk-1234567890", serialized)
        self.assertNotIn("super-secret-json-pass", serialized)
        self.assertNotIn("pw123", serialized)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", serialized)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", serialized)
        self.assertNotIn("ghp_1234567890", serialized)
        self.assertIn("[REDACTED]", serialized)
        pi_entry = next(s for s in digest["sessions"] if s["host"] == "pi")
        self.assertEqual(1, pi_entry["abandoned_branch_entries_skipped"])

    def test_setup_toctou_guard_unrecognized_db_rejection_and_rebind_sync(self) -> None:
        fake_home = self.root / "home2"
        codex = fake_home / ".codex"
        state = fake_home / ".agents" / "agent-memory"
        codex.mkdir(parents=True)
        state.mkdir(parents=True)

        def _make_git_source(name: str, body: bytes) -> tuple[Path, Path]:
            bare = self.root / f"{name}-origin.git"
            work = self.root / name
            subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "init", "-b", "main", str(work)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Owner"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "o@example.invalid"], check=True, capture_output=True)
            (work / "global").mkdir()
            (work / "global" / "AGENTS.md").write_bytes(body)
            subprocess.run(["git", "-C", str(work), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "commit", "-m", "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "remote", "add", "origin", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "push", "-u", "origin", "main"], check=True, capture_output=True)
            return work, bare

        src_a, _ = _make_git_source("src-a", b"# Same Bytes\n")
        src_b, _ = _make_git_source("src-b", b"# Same Bytes\n")

        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"PYTHONPATH", "PYTHONHOME", "CODEX_HOME", "PI_CODING_AGENT_DIR", "CLAUDE_CONFIG_DIR", "GEMINI_HOME", "AGENT_MEMORY_STATE_DIR", "AGENT_MEMORY_SKILL_ROOT"}
        }
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", return_value=fake_home):
            # 1. Unrecognized SQLite store with extra table is rejected and NOT deleted
            bad_db = codex / "agent-memory-sidecar" / "memory.sqlite"
            _write_legacy_v2_sqlite(bad_db, source_root=src_a, source_commit="0" * 40, source_sha="b" * 64, target_sha="b" * 64)
            with contextlib.closing(sqlite3.connect(bad_db)) as con:
                con.execute("CREATE TABLE custom_future_data (id INTEGER PRIMARY KEY)")
                con.commit()
            with self.assertRaises(CoreError) as bad_err:
                setup(apply=True, identity=resolve_identity(str(src_a)), global_rules_source=src_a, state_dir=state)
            self.assertEqual("unrecognized_legacy_store", bad_err.exception.code)
            self.assertTrue(bad_db.is_file())
            bad_db.unlink()

            # 2. TOCTOU between _global_materialization_plan and lock_paths is rejected without overwriting newer Codex AGENTS.md!
            import agent_memory_sidecar.codex_integration as ci_mod

            orig_plan = ci_mod._global_materialization_plan

            def racing_plan(**kwargs):
                res = orig_plan(**kwargs)
                (codex / "AGENTS.md").write_bytes(b"# Concurrent User Edit\n")
                return res

            with mock.patch.object(ci_mod, "_global_materialization_plan", side_effect=racing_plan):
                with self.assertRaises(CoreError) as race_err:
                    setup(apply=True, identity=resolve_identity(str(src_a)), global_rules_source=src_a, state_dir=state)
                self.assertEqual("setup_concurrent_modification", race_err.exception.code)
            self.assertEqual(b"# Concurrent User Edit\n", (codex / "AGENTS.md").read_bytes())
            (codex / "AGENTS.md").unlink()

            # 3. Initial setup on src_a, then explicit rebind to src_b (identical bytes, different origin) + subsequent sync!
            self.assertEqual("ok", setup(apply=True, identity=resolve_identity(str(src_a)), global_rules_source=src_a, state_dir=state)["status"])
            self.assertEqual("ok", setup(apply=True, identity=resolve_identity(str(src_b)), global_rules_source=src_b, allow_global_source_rebind=True, state_dir=state)["status"])
            sp = synchronize(state_dir=state)
            self.assertEqual("planned", sp["status"])
            applied_sync = synchronize(state_dir=state, apply=True, plan_hash=sp["plan_hash"])
            self.assertEqual("reload_required", applied_sync["status"])

            # 4. Unfinished rule journal in state/transactions blocks synchronize
            (state / "transactions" / "tx_unfinished").mkdir(parents=True)
            with self.assertRaises(CoreError) as pending_sync:
                synchronize(state_dir=state)
            self.assertEqual("pending_transaction_present", pending_sync.exception.code)


if __name__ == "__main__":
    unittest.main()

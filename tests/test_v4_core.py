from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

from agent_memory_sidecar.cli import main as cli_main
from agent_memory_sidecar.digest import build_session_digest
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.fs_safe import atomic_write_bytes, detect_secret, redact_secrets
from agent_memory_sidecar.rules import apply_rule, audit_rules, list_rules, plan_rule
from agent_memory_sidecar.setup import install_skill, run_doctor, setup_workstation
from agent_memory_sidecar.sync import ANTIGRAVITY_FILE_MAX_BYTES, ANTIGRAVITY_RULE_HEADER, sync_instructions


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return res.stdout.strip()


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")


class FsSafeTests(unittest.TestCase):
    def test_atomic_write_rejects_symlink_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.txt"
            real.write_text("safe", encoding="utf-8")
            link = root / "link.txt"
            try:
                link.symlink_to(real)
            except OSError:
                self.skipTest("symlink creation not permitted in this environment")
            with self.assertRaises(CoreError) as ctx:
                atomic_write_bytes(link, b"evil", boundary=root)
            self.assertEqual("unsafe_target_path", ctx.exception.code)
            self.assertEqual("safe", real.read_text(encoding="utf-8"))

    def test_secret_detection_and_redaction(self) -> None:
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEAsecretbody\n-----END RSA PRIVATE KEY-----"
        sample = (
            f"Use Bearer abcdefghijklmnopqrstuvwxyz123456, sk-proj-1234567890abcdefghij1234, "
            f"xoxb-1234567890-abcdefghij, https://alice:supersecret@example.com/repo, "
            f"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456ghi789 and {pem}"
        )
        self.assertIsNotNone(detect_secret(sample))
        redacted = redact_secrets(sample)
        for leaked in ("sk-proj-", "MIIEpAIBAAKCAQEAsecretbody", "xoxb-", "supersecret", "eyJhbGci"):
            self.assertNotIn(leaked, redacted)
        self.assertIn("[REDACTED:private_key]", redacted)

    def test_crlf_preservation_symlink_target_file_and_raw_block_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_bytes(
                b"# Charter\r\n\r\nLine two.\r\n\r\n"
                b"<!-- agent-memory:confirmed-rules:start -->\r\n"
                b"## Confirmed collaboration rules\r\n\r\n"
                b"### keep-crlf\r\n- When: W\r\n- Do: D\r\n- Skip: S\r\n"
                b"<!-- agent-memory:confirmed-rules:end -->\r\n"
            )
            state = root / "state"
            listed = list_rules(cwd=root, state_dir=state)
            audited = audit_rules(target="project_agents", cwd=root, state_dir=state)["reports"][0]
            self.assertEqual(listed["block_bytes"], audited["block_bytes"])

            plan = plan_rule(
                rule_id="keep-crlf", when="W", do="D2", skip="S", scope="project", cwd=root, state_dir=state
            )
            # Manual note inserted inside managed block invalidates old plan_hash!
            raw_now = agents.read_bytes()
            agents.write_bytes(raw_now.replace(b"## Confirmed collaboration rules\r\n", b"## Confirmed collaboration rules\r\n<!-- manual note -->\r\n"))
            with self.assertRaises(CoreError) as stale_ctx:
                apply_rule(
                    rule_id="keep-crlf", when="W", do="D2", skip="S", scope="project",
                    plan_hash=plan["plan_hash"], cwd=root, state_dir=state,
                )
            self.assertEqual("stale_plan", stale_ctx.exception.code)

            # Apply cleanly preserves CRLF outside managed block byte-for-byte!
            apply_rule(rule_id="keep-crlf", when="W", do="D2", skip="S", scope="project", yes=True, cwd=root, state_dir=state)
            after_raw = agents.read_bytes()
            self.assertTrue(after_raw.startswith(b"# Charter\r\n\r\nLine two.\r\n\r\n"))

            # --target-file pointing to a symlink MUST be rejected!
            link = root / "AGENTS-link.md"
            try:
                link.symlink_to(agents)
            except OSError:
                return
            with self.assertRaises(CoreError) as sym_ctx:
                apply_rule(
                    rule_id="sym-check", when="W", do="D", skip="S", scope="project",
                    yes=True, target_file=link, state_dir=state,
                )
            self.assertEqual("unsafe_target_path", sym_ctx.exception.code)


class RulesAndAuditTests(unittest.TestCase):
    def test_semantic_slug_preserves_id_and_charter_refs_across_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_text("# Charter\n\nSee `cleanup-refusal` for cleanup boundaries.\n", encoding="utf-8")
            state = root / "state"

            # Add rule with semantic slug.
            plan1 = plan_rule(
                rule_id="cleanup-refusal",
                when="When cleaning temporary files.",
                do="Stop on refusal.",
                skip="Skip unrelated files.",
                scope="project",
                cwd=root,
                state_dir=state,
            )
            self.assertEqual("ready", plan1["status"])
            self.assertEqual("deploy", plan1["operation"])
            self.assertIn("cleanup-refusal", plan1["diff"])

            # Unconfirmed apply must fail closed.
            with self.assertRaises(CoreError) as ctx:
                apply_rule(
                    rule_id="cleanup-refusal",
                    when="When cleaning temporary files.",
                    do="Stop on refusal.",
                    skip="Skip unrelated files.",
                    scope="project",
                    cwd=root,
                    state_dir=state,
                )
            self.assertEqual("confirmation_required", ctx.exception.code)

            # Confirmed apply via --yes.
            applied = apply_rule(
                rule_id="cleanup-refusal",
                when="When cleaning temporary files.",
                do="Stop on refusal.",
                skip="Skip unrelated files.",
                scope="project",
                yes=True,
                cwd=root,
                state_dir=state,
            )
            self.assertTrue(applied["applied"])

            # Edit Charter outside managed block -> plan_hash scoped to managed block stays valid!
            plan2 = plan_rule(
                rule_id="cleanup-refusal",
                when="When cleaning temporary files.",
                do="Stop immediately on refusal and inspect read-only.",
                skip="Skip unrelated files.",
                scope="project",
                cwd=root,
                state_dir=state,
            )
            text_now = agents.read_text(encoding="utf-8")
            agents.write_text(text_now.replace("# Charter", "# Charter (v2)"), encoding="utf-8")

            updated = apply_rule(
                rule_id="cleanup-refusal",
                when="When cleaning temporary files.",
                do="Stop immediately on refusal and inspect read-only.",
                skip="Skip unrelated files.",
                scope="project",
                plan_hash=plan2["plan_hash"],
                cwd=root,
                state_dir=state,
            )
            self.assertEqual("replace", updated["operation"])
            self.assertEqual("cleanup-refusal", updated["rule_id"])
            final_text = agents.read_text(encoding="utf-8")
            self.assertIn("# Charter (v2)", final_text)
            self.assertIn("### cleanup-refusal", final_text)

            # Revoke cleanly.
            revoked = apply_rule(revoke_id="cleanup-refusal", scope="project", yes=True, cwd=root, state_dir=state)
            self.assertEqual("revoke", revoked["operation"])
            self.assertEqual(0, list_rules(cwd=root, state_dir=state)["count"])

    def test_legacy_hash_rule_compat_and_seven_field_json_and_override_shadow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_text(
                "# Charter\n\nRef rule_c049db4d81a4 and missing rule_000000000000.\n\n"
                "<!-- agent-memory:confirmed-rules:start -->\n"
                "## Confirmed collaboration rules\n\n"
                "### rule_c049db4d81a4\n"
                "- When: Old trigger.\n"
                "- Do: Old action.\n"
                "- Skip: Old skip.\n"
                "<!-- agent-memory:confirmed-rules:end -->\n",
                encoding="utf-8",
            )
            state = root / "state"
            listed = list_rules(cwd=root, state_dir=state)
            self.assertEqual(1, listed["count"])
            self.assertTrue(listed["rules"][0]["legacy_hash_id"])

            # Audit detects dangling reference and upgradeable legacy hash ID.
            rep = audit_rules(target="project_agents", cwd=root, state_dir=state)["reports"][0]
            self.assertEqual(["rule_000000000000"], rep["dangling_refs"])
            kinds = {f["kind"] for f in rep["findings"]}
            self.assertIn("dangling_charter_ref", kinds)
            self.assertIn("legacy_hash_ids_upgradeable", kinds)

            # Legacy 7-field JSON supersedes old rule cleanly without persisting why/evidence.
            legacy_payload = json.dumps({
                "trigger": "When editing config.",
                "action": "Validate schema first.",
                "skip_boundary": "Skip read-only checks.",
                "scope": "project",
                "why": "NEVER_PERSIST_WHY",
                "evidence": "NEVER_PERSIST_EVIDENCE",
                "instruction_target": "project_agents",
            })
            apply_rule(from_json=legacy_payload, supersedes=["rule_c049db4d81a4"], yes=True, cwd=root, state_dir=state)
            saved = agents.read_text(encoding="utf-8")
            self.assertNotIn("NEVER_PERSIST_WHY", saved)
            self.assertNotIn("### rule_c049db4d81a4", saved)
            self.assertIn("Ref rule_c049db4d81a4", saved)  # Outside managed block preserved verbatim!

            # Reject secrets in rule text.
            with self.assertRaises(CoreError) as sec_ctx:
                plan_rule(
                    rule_id="bad-sec",
                    when="Always",
                    do="Use sk-proj-1234567890abcdefghijklmnop",
                    skip="Never",
                    scope="project",
                    cwd=root,
                    state_dir=state,
                )
            self.assertEqual("secret_detected", sec_ctx.exception.code)

            # Non-empty AGENTS.override.md blocks operations.
            (root / "AGENTS.override.md").write_text("# Override\n", encoding="utf-8")
            with self.assertRaises(CoreError) as ov_ctx:
                list_rules(cwd=root, state_dir=state)
            self.assertEqual("instruction_target_shadowed", ov_ctx.exception.code)


class SyncAndGlobalProjectionTests(unittest.TestCase):
    def test_four_host_zero_clone_sync_drift_guard_global_rule_apply_and_unenroll(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_repo = root / "canonical"
            _init_git_repo(src_repo)
            (src_repo / "global").mkdir()
            (src_repo / "global" / "AGENTS.md").write_text(
                "# Global Charter\n\nCore principles.\n\n"
                "<!-- agent-memory:confirmed-rules:start -->\n"
                "## Confirmed collaboration rules\n"
                "<!-- agent-memory:confirmed-rules:end -->\n",
                encoding="utf-8",
            )
            _git(src_repo, "add", ".")
            _git(src_repo, "commit", "-m", "init global instructions")

            state = root / "state"
            codex = root / "codex"
            pi = root / "pi"
            claude = root / "claude"
            ag = root / "antigravity"

            # Apply initial sync across all 4 hosts.
            res = sync_instructions(
                apply=True,
                source=str(src_repo),
                codex_home=codex,
                pi_agent_dir=pi,
                claude_home=claude,
                antigravity_home=ag,
                state_dir=state,
            )
            self.assertTrue(res["changed"])
            self.assertTrue((codex / "AGENTS.md").is_file())
            self.assertTrue((pi / "AGENTS.md").is_file())
            self.assertTrue((claude / "CLAUDE.md").is_file())
            ag_charter = ag / "config" / "rules" / "01-global-charter.md"
            ag_rules = ag / "config" / "rules" / "02-confirmed-rules.md"
            self.assertTrue(ag_charter.read_text(encoding="utf-8").startswith(ANTIGRAVITY_RULE_HEADER))
            self.assertTrue(ag_rules.is_file())
            self.assertFalse((state / "sources").exists())  # Zero clone directory!

            # Idempotent noop re-run.
            noop = sync_instructions(apply=False, state_dir=state)
            self.assertFalse(noop["changed"])

            # Global rule apply updates source AND all 4 enrolled hosts atomically.
            g_res = apply_rule(
                rule_id="no-force-push",
                when="When pushing Git branches.",
                do="Never force push without explicit confirmation.",
                skip="Skip if user explicitly authorized force push.",
                scope="global",
                yes=True,
                state_dir=state,
            )
            self.assertTrue(g_res["applied"])
            self.assertEqual({"codex", "pi", "claude", "antigravity"}, set(g_res["projected_hosts"]))
            self.assertIn("### no-force-push", (codex / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIn("### no-force-push", ag_rules.read_text(encoding="utf-8"))

            # Manual edit on Claude triggers fail-closed drift guard.
            (claude / "CLAUDE.md").write_text("# Manually modified\n", encoding="utf-8")
            with self.assertRaises(CoreError) as d_ctx:
                sync_instructions(apply=False, from_local=True, state_dir=state)
            self.assertEqual("host_target_drift", d_ctx.exception.code)

            # Adopt existing drift and then unenroll Antigravity & Claude cleanly.
            cur_sha = d_ctx.exception.detail["actions"]["claude"]["target_sha256"]
            sync_instructions(apply=True, from_local=True, adopt_existing=[f"claude={cur_sha}"], state_dir=state)
            sync_instructions(apply=True, from_local=True, unenroll_claude=True, unenroll_antigravity=True, state_dir=state)
            self.assertFalse((claude / "CLAUDE.md").exists())
            self.assertFalse(ag_charter.exists())
            self.assertFalse(ag_rules.exists())

            # Exceeding Antigravity 24 KB limit fails closed.
            (src_repo / "global" / "AGENTS.md").write_text("# Huge\n" + ("a" * (ANTIGRAVITY_FILE_MAX_BYTES + 50)) + "\n", encoding="utf-8")
            with self.assertRaises(CoreError) as sz_ctx:
                sync_instructions(apply=False, from_local=True, antigravity_home=ag, state_dir=state)
            self.assertEqual("antigravity_rule_size_exceeded", sz_ctx.exception.code)

    def test_sync_unenroll_unmanaged_broken_symlink_override_and_global_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_repo = root / "canonical"
            _init_git_repo(src_repo)
            (src_repo / "global").mkdir()
            orig_doc = (
                "# Global\n\n"
                "<!-- agent-memory:confirmed-rules:start -->\n"
                "## Confirmed collaboration rules\n"
                "<!-- agent-memory:confirmed-rules:end -->\n"
            )
            (src_repo / "global" / "AGENTS.md").write_text(orig_doc, encoding="utf-8")
            _git(src_repo, "add", ".")
            _git(src_repo, "commit", "-m", "init")

            state = root / "state"
            codex = root / "codex"
            pi = root / "pi"
            unmanaged_claude = root / "unmanaged-claude"
            unmanaged_claude.mkdir()
            (unmanaged_claude / "CLAUDE.md").write_text("# User private instructions\n", encoding="utf-8")

            # Initial sync (Codex + Pi only).
            sync_instructions(apply=True, source=str(src_repo), codex_home=codex, pi_agent_dir=pi, state_dir=state)

            # Unenrolling a NEVER-enrolled Claude home with existing CLAUDE.md MUST fail closed and preserve file!
            with self.assertRaises(CoreError) as u_ctx:
                sync_instructions(apply=True, claude_home=unmanaged_claude, unenroll_claude=True, state_dir=state)
            self.assertEqual("host_target_drift", u_ctx.exception.code)
            self.assertEqual("# User private instructions\n", (unmanaged_claude / "CLAUDE.md").read_text(encoding="utf-8"))

            # Non-empty Codex AGENTS.override.md blocks both sync and global rule apply!
            (codex / "AGENTS.override.md").write_text("# Shadow\n", encoding="utf-8")
            with self.assertRaises(CoreError) as ov_sync:
                sync_instructions(apply=False, state_dir=state)
            self.assertEqual("instruction_target_shadowed", ov_sync.exception.code)
            with self.assertRaises(CoreError) as ov_rule:
                apply_rule(rule_id="r1", when="W", do="D", skip="S", scope="global", yes=True, state_dir=state)
            self.assertEqual("instruction_target_shadowed", ov_rule.exception.code)
            (codex / "AGENTS.override.md").unlink()

            # Rollback canonical Owner if a later host write fails (simulate pi home replaced by a file after pre-check or broken dir).
            # Replace pi/AGENTS.md with a broken symlink -> sync dry-run fails closed immediately!
            (pi / "AGENTS.md").unlink()
            try:
                (pi / "AGENTS.md").symlink_to(root / "nonexistent-target")
            except OSError:
                return
            with self.assertRaises(CoreError) as brk:
                sync_instructions(apply=False, state_dir=state)
            self.assertEqual("unsafe_target_path", brk.exception.code)
            (pi / "AGENTS.md").unlink()
            # Re-sync pi cleanly, then test multi-host rollback when write_host_projection raises mid-transaction.
            sync_instructions(apply=True, state_dir=state)
            from unittest.mock import patch
            with patch("agent_memory_sidecar.rules.write_host_projection", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    apply_rule(rule_id="rolled-back", when="W", do="D", skip="S", scope="global", yes=True, state_dir=state)
            # Canonical global/AGENTS.md MUST be restored to original content!
            self.assertEqual(orig_doc, (src_repo / "global" / "AGENTS.md").read_text(encoding="utf-8"))

    def test_wave2_offline_fetch_unenroll_isolation_symlink_loop_and_nested_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Symlink directory pointing back to boundary must be rejected!
            ag = root / "ag"
            (ag / "config").mkdir(parents=True)
            try:
                (ag / "config" / "rules").symlink_to(ag)
            except OSError:
                pass
            else:
                with self.assertRaises(CoreError) as loop_ctx:
                    atomic_write_bytes(ag / "config" / "rules" / "01-global-charter.md", b"x", boundary=ag)
                self.assertEqual("unsafe_target_path", loop_ctx.exception.code)

            # 2. Regular file occupying parent dir raises CoreError, not raw NotADirectoryError.
            blocker = root / "not-a-dir"
            blocker.write_text("file", encoding="utf-8")
            with self.assertRaises(CoreError) as f_ctx:
                atomic_write_bytes(blocker / "child.md", b"x", boundary=root)
            self.assertEqual("unsafe_target_path", f_ctx.exception.code)

            # 3. Unenroll with NO source configured does not crash; mismatched home rejected!
            empty_state = root / "state-empty"
            cl_a = root / "cl-a"
            cl_b = root / "cl-b"
            cl_a.mkdir()
            cl_b.mkdir()
            res_noop = sync_instructions(apply=False, unenroll_claude=True, state_dir=empty_state)
            self.assertEqual("noop", res_noop["hosts"]["claude"]["action"])

            src_repo = root / "canonical"
            remote_bare = root / "remote.git"
            _init_git_repo(src_repo)
            (src_repo / "global").mkdir()
            (src_repo / "global" / "AGENTS.md").write_text("# Global\n", encoding="utf-8")
            _git(src_repo, "add", ".")
            _git(src_repo, "commit", "-m", "init")
            subprocess.run(["git", "init", "--bare", str(remote_bare)], check=True, capture_output=True)
            _git(src_repo, "remote", "add", "origin", str(remote_bare))
            _git(src_repo, "push", "-u", "origin", "main")

            state = root / "state"
            sync_instructions(apply=True, source=str(src_repo), codex_home=root / "cx", pi_agent_dir=root / "pi", claude_home=cl_a, state_dir=state)
            with self.assertRaises(CoreError) as mis_ctx:
                sync_instructions(apply=False, claude_home=cl_b, unenroll_claude=True, state_dir=state)
            self.assertEqual("invalid_request", mis_ctx.exception.code)

            # 4. Offline remote fetch failure MUST fail closed (not project stale cached origin/main)!
            _git(src_repo, "remote", "set-url", "origin", str(root / "missing-remote.git"))
            with self.assertRaises(CoreError) as off_ctx:
                sync_instructions(apply=False, state_dir=state)
            self.assertEqual("source_fetch_failed", off_ctx.exception.code)

            # 5. Nested independent Git repo excluded from parent digest!
            parent_repo = root / "parent-repo"
            _init_git_repo(parent_repo)
            (parent_repo / "a.txt").write_text("a\n", encoding="utf-8")
            _git(parent_repo, "add", ".")
            _git(parent_repo, "commit", "-m", "p")
            nested = parent_repo / "nested-repo"
            _init_git_repo(nested)
            (nested / "b.txt").write_text("b\n", encoding="utf-8")
            _git(nested, "add", ".")
            _git(nested, "commit", "-m", "n")

            cx_home = root / "cx-digest"
            c_dir = cx_home / "sessions" / "2026" / "12" / "07"
            c_dir.mkdir(parents=True)
            (c_dir / "nested.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": {"cwd": str(nested)}}) + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Nested secret prompt"}}) + "\n",
                encoding="utf-8",
            )
            dg = build_session_digest(workspace=parent_repo, host="codex", days=30, limit=10, state_dir=empty_state, codex_home=cx_home)
            self.assertEqual(0, dg["host_counts"]["codex"])

            # 6. Short-payload JWT, anthropic key label, and non-HTTP credential URL redacted!
            red = redact_secrets("sk-ant-1234567890abcdefghijklmnop eyJhbGciOiJub25lIn0.e30.abcdefghijkl postgres://u:pw@db/prod")
            self.assertIn("[REDACTED:anthropic_key]", red)
            self.assertIn("[REDACTED:jwt]", red)
            self.assertIn("[REDACTED:url_credentials]", red)


class DigestFourHostRecallTests(unittest.TestCase):
    def test_worktree_codex_workspace_first_pi_and_t3_antigravity_recall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "my-repo"
            _init_git_repo(repo)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            wt = root / "wt-feature"
            _git(repo, "worktree", "add", "-b", "feat/x", str(wt))

            # 1. Codex session in worktree matches main repo!
            codex_home = root / "codex"
            c_dir = codex_home / "sessions" / "2026" / "12" / "07"
            c_dir.mkdir(parents=True)
            (c_dir / "s1.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": {"cwd": str(wt)}}) + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Fix worktree recall sk-proj-1234567890abcdefghijklmnop"}}) + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Resolved via git common dir."}}) + "\n",
                encoding="utf-8",
            )

            # 2. Pi session with >130 unrelated sessions does NOT drop matching workspace + follows active /tree!
            pi_dir = root / "pi"
            unrelated = pi_dir / "sessions" / "--tmp-other-repo--"
            unrelated.mkdir(parents=True)
            for idx in range(135):
                (unrelated / f"u{idx}.jsonl").write_text('{"type":"session","cwd":"/tmp/other-repo"}\n', encoding="utf-8")
            norm_repo = str(repo.resolve()).strip("/").replace(":", "").replace("/", "-").replace("\\", "-")
            pi_ws = pi_dir / "sessions" / f"--{norm_repo}--"
            pi_ws.mkdir(parents=True)
            (pi_ws / "p1.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session", "id": "root", "cwd": str(repo.resolve())}),
                    json.dumps({"type": "message", "id": "dead", "parentId": "root", "message": {"role": "user", "content": "ABANDONED_BRANCH"}}),
                    json.dumps({"type": "message", "id": "u1", "parentId": "root", "message": {"role": "user", "content": "Active Pi prompt"}}),
                    json.dumps({"type": "message", "id": "a1", "parentId": "u1", "message": {"role": "assistant", "content": "Active Pi answer"}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # 3. Antigravity headerless transcript that only read_file'd repo MUST be workspace_unknown (no cross-repo bleed!)
            ag_brain = root / "ag" / "antigravity-acp" / "brain"
            logs_unk = ag_brain / "conv-unknown" / ".system_generated" / "logs"
            logs_unk.mkdir(parents=True)
            (logs_unk / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<t3_code_instructions>long...", "truncated_fields": ["content"]}),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": f'"{repo.resolve() / "README.md"}"'}}]}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "Cross-repo read only."}),
                ]) + "\n",
                encoding="utf-8",
            )
            (logs_unk / "transcript_full.jsonl").write_text(
                json.dumps({
                    "type": "USER_INPUT",
                    "content": "<t3_code_instructions>Boilerplate...</t3_code_instructions>\n<user_request>Headerless Foreign Session</user_request>",
                }) + "\n",
                encoding="utf-8",
            )

            # 3b. Antigravity session with authoritative header for repo A + another for repo B (both known repos resolve cleanly!)
            other_repo = root / "other-repo"
            _init_git_repo(other_repo)
            logs_a = ag_brain / "conv-repo-a" / ".system_generated" / "logs"
            logs_a.mkdir(parents=True)
            (logs_a / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<t3_code_instructions>long...", "truncated_fields": ["content"]}),
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "不要过拟合和过度防御，遵守第一性原理 $lly-memory $lly-fresh-eyes"}),
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "？"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "临时验证脚本 `probe_sync.py` 已物理删除并回读 ABSENT。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            (logs_a / "transcript_full.jsonl").write_text(
                json.dumps({
                    "type": "USER_INPUT",
                    "content": f"Active Workspaces:\n- {repo.resolve()}\n<t3_code_instructions>Boilerplate...</t3_code_instructions>\n<user_request>Real Antigravity Request</user_request>",
                }) + "\n",
                encoding="utf-8",
            )
            logs_b = ag_brain / "conv-repo-b" / ".system_generated" / "logs"
            logs_b.mkdir(parents=True)
            (logs_b / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": f"Command Working Directory: {other_repo.resolve()}\n<user_request>Repo B Task</user_request>"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "Done B."}),
                ]) + "\n",
                encoding="utf-8",
            )
            # 3c. Antigravity blind-review subagent session with authoritative header (filtered by default, included with --include-subagents)
            logs_sub = ag_brain / "conv-subagent" / ".system_generated" / "logs"
            logs_sub.mkdir(parents=True)
            (logs_sub / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": f"Command Working Directory: {repo.resolve()}\n<user_request>Act as the review sub-agent. BLIND_RUN_INVALID check.</user_request>"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "NO_BLOCKER_OBSERVED"}),
                ]) + "\n",
                encoding="utf-8",
            )

            # 4. Antigravity Q&A session (zero tool_calls, workspace ONLY in transcript_full.jsonl line 0)
            logs_qa = ag_brain / "conv-qa" / ".system_generated" / "logs"
            logs_qa.mkdir(parents=True)
            (logs_qa / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<t3_code_instructions>...", "truncated_fields": ["content"]}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "Direct Q&A answer."}),
                ]) + "\n",
                encoding="utf-8",
            )
            (logs_qa / "transcript_full.jsonl").write_text(
                json.dumps({
                    "type": "USER_INPUT",
                    "content": f"Command Working Directory: {repo.resolve()}\n<user_request>Explain architecture</user_request>",
                }) + "\n",
                encoding="utf-8",
            )

            # 4b. Codex injected AGENTS.md wrapper + duplicate response_item/event_msg must NOT pollute first_request!
            (c_dir / "s2_wrapper.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": str(repo)}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "# AGENTS.md instructions for repo\n<INSTRUCTIONS>big charter</INSTRUCTIONS>"}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "<environment_context><cwd>repo</cwd></environment_context>"}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "Actual Codex prompt after wrapper"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "Actual Codex prompt after wrapper"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Done."}}),
                ]) + "\n",
                encoding="utf-8",
            )
            # 4c. Legacy bare `# AGENTS.md instructions\n\n<INSTRUCTIONS>` wrapper (no `for `) must ALSO be skipped,
            # while a real user message starting with `# AGENTS.md instructions\n...` WITHOUT `<INSTRUCTIONS>` is kept!
            (c_dir / "s3_bare_wrapper.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": str(repo)}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "# AGENTS.md instructions\n\n<INSTRUCTIONS>\nGlobal charter body\n</INSTRUCTIONS>"}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "Actual Codex prompt after bare wrapper"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Bare done."}}),
                ]) + "\n",
                encoding="utf-8",
            )
            (c_dir / "s4_real_heading.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"cwd": str(repo)}}),
                    json.dumps({"type": "response_item", "payload": {"role": "user", "content": "# AGENTS.md instructions\nPlease trim redundant bullets."}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "Trimmed."}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # 5. Claude repo with newer sibling prefix folder (-other) must NOT crowd out exact repo!
            claude_home = root / "claude"
            import re as _re
            enc_exact = _re.sub(r"[^A-Za-z0-9-]", "-", str(repo.resolve()).replace("\\", "/").rstrip("/"))
            sib = claude_home / "projects" / f"{enc_exact}-other"
            sib.mkdir(parents=True)
            for idx in range(3):
                (sib / f"sib{idx}.jsonl").write_text(
                    json.dumps({"cwd": f"{repo.resolve()}-other", "message": {"role": "user", "content": "Sibling noise"}}) + "\n",
                    encoding="utf-8",
                )
            exact_cl = claude_home / "projects" / enc_exact
            exact_cl.mkdir(parents=True)
            (exact_cl / "c1.jsonl").write_text(
                json.dumps({"cwd": str(repo.resolve()), "message": {"role": "user", "content": "Exact Claude request"}}) + "\n",
                encoding="utf-8",
            )

            digest = build_session_digest(
                workspace=repo,
                days=30,
                limit=10,
                state_dir=root / "state",
                codex_home=codex_home,
                pi_agent_dir=pi_dir,
                claude_home=claude_home,
                antigravity_brain_dirs=[ag_brain],
            )
            self.assertEqual(4, digest["host_counts"]["codex"])
            self.assertEqual(1, digest["host_counts"]["pi"])
            self.assertEqual(1, digest["host_counts"]["claude"])
            self.assertEqual(2, digest["host_counts"]["antigravity"])
            self.assertEqual(1, digest["antigravity_workspace_unknown"])
            self.assertEqual(1, digest["filtered_subagents"])
            codex_reqs = {s["first_request"] for s in digest["sessions"] if s["host"] == "codex"}
            self.assertTrue(any("[REDACTED:" in r for r in codex_reqs))
            self.assertIn("Actual Codex prompt after wrapper", codex_reqs)
            self.assertIn("Actual Codex prompt after bare wrapper", codex_reqs)
            self.assertIn("# AGENTS.md instructions Please trim redundant bullets.", codex_reqs)
            self.assertFalse(any("<INSTRUCTIONS>" in r for r in codex_reqs))
            s2_entry = next(s for s in digest["sessions"] if s["first_request"] == "Actual Codex prompt after wrapper")
            self.assertEqual(1, s2_entry["turns"])
            by_host = {s["host"]: s for s in digest["sessions"] if s["host"] in ("pi", "claude")}
            self.assertEqual("Active Pi prompt", by_host["pi"]["first_request"])
            self.assertNotIn("ABANDONED_BRANCH", json.dumps(digest))
            self.assertEqual("Exact Claude request", by_host["claude"]["first_request"])
            ag_reqs = {s["first_request"] for s in digest["sessions"] if s["host"] == "antigravity"}
            self.assertEqual({"Real Antigravity Request", "Explain architecture"}, ag_reqs)
            self.assertNotIn("Headerless Foreign Session", json.dumps(digest))
            self.assertNotIn("Repo B Task", json.dumps(digest))
            fr = digest["friction_signals"]
            self.assertEqual(1, fr["overfit_or_defense_warnings"])
            self.assertEqual(1, fr["incantation_turns"])
            self.assertEqual(1, fr["multi_skill_tag_turns"])
            self.assertEqual(1, fr["stall_pings"])
            self.assertEqual(1, fr["temp_script_cleanups"])
            self.assertIn("probe_sync.py", fr["cleaned_script_names"])

            # Verify repo B also resolves cleanly (not achieving zero-bleed by dropping everything!)
            digest_b = build_session_digest(
                workspace=other_repo,
                host="antigravity",
                days=30,
                limit=10,
                state_dir=root / "state",
                antigravity_brain_dirs=[ag_brain],
            )
            self.assertEqual(1, digest_b["host_counts"]["antigravity"])
            self.assertEqual("Repo B Task", digest_b["sessions"][0]["first_request"])

            # Verify include_subagents=True restores the filtered blind-review session
            digest_with_sub = build_session_digest(
                workspace=repo,
                host="antigravity",
                days=30,
                limit=10,
                include_subagents=True,
                state_dir=root / "state",
                antigravity_brain_dirs=[ag_brain],
            )
            self.assertEqual(3, digest_with_sub["host_counts"]["antigravity"])
            self.assertEqual(0, digest_with_sub["filtered_subagents"])

    def test_antigravity_acp_conversation_summaries_db_resolves_headerless_transcripts(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "target-repo"
            other_repo = root / "other-repo"
            _init_git_repo(repo)
            _init_git_repo(other_repo)

            # Include space and '#' in directory name to exercise SQLite read-only URI escaping.
            acp_root = root / "ag #1" / "antigravity-acp"
            ag_brain = acp_root / "brain"
            ag_brain.mkdir(parents=True)

            db_path = acp_root / "conversation_summaries.db"
            con = sqlite3.connect(str(db_path))
            con.execute(
                """
                CREATE TABLE conversation_summaries (
                    conversation_id TEXT PRIMARY KEY,
                    workspace_uris TEXT NOT NULL,
                    parent_conversation_id TEXT NOT NULL DEFAULT '',
                    nesting_depth INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            con.executemany(
                "INSERT INTO conversation_summaries (conversation_id, workspace_uris, parent_conversation_id, nesting_depth) VALUES (?, ?, ?, ?)",
                [
                    (
                        "conv-acp-match",
                        json.dumps([(root / "attachments").resolve().as_uri(), repo.resolve().as_uri()]),
                        "",
                        0,
                    ),
                    (
                        "conv-acp-other",
                        json.dumps([other_repo.resolve().as_uri()]),
                        "",
                        0,
                    ),
                    (
                        "conv-acp-subagent",
                        json.dumps([repo.resolve().as_uri()]),
                        "conv-acp-match",
                        1,
                    ),
                    (
                        "conv-empty-uris",
                        "[]",
                        "",
                        0,
                    ),
                ],
            )
            con.commit()
            con.close()

            def _write_headerless(cid: str, req: str, resp: str) -> None:
                ldir = ag_brain / cid / ".system_generated" / "logs"
                ldir.mkdir(parents=True)
                (ldir / "transcript.jsonl").write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<t3_code_instructions>...", "truncated_fields": ["content"]}),
                        json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": str(repo.resolve() / "README.md")}}]}),
                        json.dumps({"type": "PLANNER_RESPONSE", "response": resp}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                (ldir / "transcript_full.jsonl").write_text(
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": (
                            "<USER_REQUEST>\n<t3_code_instructions>...</t3_code_instructions>\n\n"
                            f"<user_request>{req}\n<assistant_citations>[{{\"id\":\"q1\"}}]</assistant_citations></user_request>"
                            "<runtime_info>rt</runtime_info>\n</USER_REQUEST>\n"
                            "<USER_SETTINGS_CHANGE>Model changed</USER_SETTINGS_CHANGE>"
                        ),
                    }) + "\n",
                    encoding="utf-8",
                )

            _write_headerless(
                "conv-acp-match",
                "You are in a side chat beside the main thread.\n\nMain thread activity:\n- cmd\n\nUser message:\nModern ACP headerless request",
                "Modern ACP outcome",
            )
            _write_headerless("conv-acp-other", "Foreign ACP request", "Foreign outcome")
            _write_headerless("conv-acp-subagent", "Child worker slice", "Child slice done")
            _write_headerless("conv-empty-uris", "Unbound session", "Unbound outcome")

            dg = build_session_digest(
                workspace=repo,
                host="antigravity",
                days=30,
                limit=10,
                state_dir=root / "state",
                antigravity_brain_dirs=[ag_brain],
            )
            self.assertEqual(1, dg["host_counts"]["antigravity"])
            self.assertEqual("Modern ACP headerless request", dg["sessions"][0]["first_request"])
            self.assertEqual(1, dg["filtered_subagents"])
            self.assertEqual(1, dg["antigravity_workspace_unknown"])
            self.assertNotIn("Foreign ACP request", json.dumps(dg))
            self.assertNotIn("Unbound session", json.dumps(dg))

            dg_sub = build_session_digest(
                workspace=repo,
                host="antigravity",
                days=30,
                limit=10,
                include_subagents=True,
                state_dir=root / "state",
                antigravity_brain_dirs=[ag_brain],
            )
            self.assertEqual(2, dg_sub["host_counts"]["antigravity"])
            self.assertEqual(0, dg_sub["filtered_subagents"])


class SetupDoctorAndCliTests(unittest.TestCase):
    def test_single_source_skill_install_isolated_bs_entry_and_legacy_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            (state / "locks").mkdir(parents=True)
            (state / "locks" / "stale.lock").write_bytes(b"")
            (state / "sources" / "old").mkdir(parents=True)
            ro_pack = state / "sources" / "old" / "pack.idx"
            ro_pack.write_bytes(b"pack")
            os.chmod(ro_pack, stat.S_IREAD)
            skills_root = root / "skills"

            res = setup_workstation(
                apply=True,
                prune_legacy_cache=True,
                state_dir=state,
                skill_roots=[skills_root],
            )
            self.assertEqual("apply", res["mode"])
            self.assertFalse((state / "locks").exists())
            self.assertFalse((state / "sources").exists())

            entry = skills_root / "lly-memory" / "scripts" / "agent-memory.py"
            self.assertTrue(entry.is_file())
            poison = root / "poison"
            poison.mkdir(parents=True)
            (poison / "json.py").write_text("raise RuntimeError('PYTHONPATH leaked')\n", encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONPATH"] = str(poison)
            env["AGENT_MEMORY_STATE_DIR"] = str(state)
            proc = subprocess.run(
                [sys.executable, "-B", "-E", "-S", str(entry), "rule", "list", "--cwd", str(root)],
                env=env, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
            )
            self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual("agent_memory_result_v1", payload["contract_version"])
            self.assertEqual("ok", payload["status"])

            doc = run_doctor(state_dir=state, skill_roots=[skills_root])
            self.assertTrue(doc["healthy"])
            self.assertTrue(doc["skills"][0]["ok"])

            # Receipt must include entry script and every copied runtime .py module, and doctor must catch tampering/deletion.
            receipt_path = skills_root / "lly-memory" / "source.json"
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertIn("scripts/agent-memory.py", receipt["files"])
            self.assertIn("scripts/agent_memory_sidecar/cli.py", receipt["files"])
            self.assertIn("scripts/agent_memory_sidecar/rules.py", receipt["files"])

            # Tamper runtime module -> doctor turns unhealthy with skill_hash_mismatch
            cli_mod = skills_root / "lly-memory" / "scripts" / "agent_memory_sidecar" / "cli.py"
            orig_cli = cli_mod.read_bytes()
            cli_mod.write_bytes(orig_cli + b"\n# tampered\n")
            doc_tampered = run_doctor(state_dir=state, skill_roots=[skills_root])
            self.assertFalse(doc_tampered["healthy"])
            self.assertFalse(doc_tampered["skills"][0]["ok"])
            self.assertTrue(any(i["kind"] == "skill_hash_mismatch" for i in doc_tampered["issues"]))

            # Delete runtime module -> doctor turns unhealthy with skill_file_missing
            cli_mod.unlink()
            doc_missing = run_doctor(state_dir=state, skill_roots=[skills_root])
            self.assertFalse(doc_missing["healthy"])
            self.assertTrue(any(i["kind"] == "skill_file_missing" for i in doc_missing["issues"]))

            # Restore module & test backward-compat with older v4.1.3 receipt containing only SKILL.md
            cli_mod.write_bytes(orig_cli)
            legacy_receipt = dict(receipt, files={"SKILL.md": receipt["files"]["SKILL.md"]})
            receipt_path.write_text(json.dumps(legacy_receipt), encoding="utf-8")
            doc_legacy = run_doctor(state_dir=state, skill_roots=[skills_root])
            self.assertTrue(doc_legacy["healthy"])
            self.assertTrue(doc_legacy["skills"][0]["ok"])

    def test_digest_separates_turn0_opening_framing_from_mid_session_friction(self) -> None:
        from agent_memory_sidecar.digest import _extract_session_friction

        opening_only = _extract_session_friction(
            ["请按第一性原理与消融原则做深度评审，检查是否存在过拟合和过度防御"],
            ["已完成评审。"],
        )
        self.assertEqual(0, opening_only["overfit_or_defense_warnings"])
        self.assertEqual(0, opening_only["incantation_turns"])
        self.assertEqual(1, opening_only["opening_framing_turns"])

        mid_session = _extract_session_friction(
            [
                "帮我修这个接口",
                "这里明显过度防御且过拟合了，回到第一性原理",
            ],
            ["已收敛。"],
        )
        self.assertEqual(1, mid_session["overfit_or_defense_warnings"])
        self.assertEqual(1, mid_session["incantation_turns"])
        self.assertEqual(0, mid_session["opening_framing_turns"])

    def test_cli_human_and_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text("# Demo\n", encoding="utf-8")
            rc = cli_main(["rule", "list", "--cwd", str(root), "--state-dir", str(root / "state"), "--format", "human"])
            self.assertEqual(0, rc)


if __name__ == "__main__":
    unittest.main()

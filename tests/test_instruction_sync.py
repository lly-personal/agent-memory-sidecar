from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent_memory_sidecar import cli, instruction_sync as sync
from agent_memory_sidecar.errors import CoreError


def _create_legacy_v2_store(store_file: Path, *, source_root: Path, source_commit: str, digest: str) -> None:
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
        for tbl in (
            "prompt_events",
            "runtime_sessions",
            "proposal_tokens",
            "approval_consumptions",
            "runtime_installation",
        ):
            con.execute(f"CREATE TABLE {tbl} (singleton INTEGER PRIMARY KEY)")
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
            "INSERT INTO global_instruction_binding VALUES (1, 'v3', ?, ?, ?, ?, '2026-01-01T00:00:00Z')",
            (str(source_root), source_commit, digest, digest),
        )
        con.commit()


class InstructionSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template = tempfile.TemporaryDirectory()
        troot = Path(cls._template.name)
        cls._template_source = troot / "source"
        cls._template_remote = troot / "remote.git"
        cls._template_source.mkdir()
        cls.git(cls._template_source, "init", "-b", "main")
        cls.git(cls._template_source, "config", "user.name", "Fixture")
        cls.git(cls._template_source, "config", "user.email", "fixture@example.invalid")
        cls.git(cls._template_source, "config", "core.autocrlf", "false")
        (cls._template_source / "global").mkdir()
        (cls._template_source / "global" / "AGENTS.md").write_bytes(b"# Fixture rules\nUse evidence.\n")
        cls.git(cls._template_source, "add", ".")
        cls.git(cls._template_source, "commit", "-m", "initial")
        cls.git(troot, "init", "--bare", str(cls._template_remote))
        cls.git(cls._template_source, "remote", "add", "origin", str(cls._template_remote))
        cls.git(cls._template_source, "push", "-u", "origin", "main")

    @classmethod
    def tearDownClass(cls):
        cls._template.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.remote = self.root / "remote.git"
        self.codex = self.root / "codex"
        self.pi = self.root / "pi"
        self.state = self.root / "state"
        shutil.copytree(self._template_source, self.source)
        shutil.copytree(self._template_remote, self.remote)
        cfg = self.source / ".git" / "config"
        cfg_text = cfg.read_text(encoding="utf-8")
        escaped_url = self.remote.as_posix().replace("\\", "\\\\").replace('"', '\\"')
        cfg_text = re.sub(r'(?m)^(\s*url\s*=\s*).*$', lambda match: f'{match.group(1)}"{escaped_url}"', cfg_text, count=1)
        cfg.write_text(cfg_text, encoding="utf-8")
        env = patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(self.codex),
                "PI_CODING_AGENT_DIR": str(self.pi),
                "CLAUDE_CONFIG_DIR": "",
                "GEMINI_HOME": "",
                "AGENT_MEMORY_STATE_DIR": str(self.state),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.kw = dict(source=self.source, codex_home=self.codex, pi_agent_dir=self.pi, state_dir=self.state)

    @staticmethod
    def git(root, *args):
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
        if result.returncode:
            raise AssertionError(result.stderr.decode(errors="replace"))
        return result.stdout.decode().strip()

    def saved_state(self) -> dict:
        return sync._record(self.state / "instruction-sync.json") or {}

    def host_binding(self, host_name: str, home: Path) -> dict | None:
        return sync._binding(home, self.saved_state(), host_name)

    def deploy(self, **kwargs):
        options = {**self.kw, **kwargs}
        plan = sync.synchronize(**options)
        return sync.synchronize(**options, apply=True, plan_hash=plan["plan_hash"])

    def assert_error(self, code, **kwargs):
        with self.assertRaises(CoreError) as raised:
            sync.synchronize(**{**self.kw, **kwargs})
        self.assertEqual(code, raised.exception.code)

    def publish(self, data=b"# Fixture rules\nVerify actual entrypoints.\n"):
        (self.source / "global" / "AGENTS.md").write_bytes(data)
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-m", "update")
        self.git(self.source, "push")
        return data

    def test_preview_has_no_persistent_writes(self):
        result = sync.synchronize(**self.kw)
        self.assertEqual("planned", result["status"])
        for path in (self.codex, self.pi, self.state):
            self.assertFalse(path.exists())
        self.assertEqual("", self.git(self.source, "status", "--porcelain"))

    def test_cli_entry_deploys_both_hosts_preserves_editable_source_and_creates_no_sqlite(self):
        args = [
            "instructions",
            "sync",
            "--source",
            str(self.source),
            "--codex-home",
            str(self.codex),
            "--pi-agent-dir",
            str(self.pi),
            "--state-dir",
            str(self.state),
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, cli.main(args))
        plan = json.loads(output.getvalue())["data"]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, cli.main([*args, "--apply", "--plan-hash", plan["plan_hash"]]))
        receipt = json.loads(output.getvalue())["data"]
        self.assertEqual("reload_required", receipt["status"])
        expected = (self.source / "global" / "AGENTS.md").read_bytes()
        for name, home in (("codex", self.codex), ("pi", self.pi)):
            self.assertEqual(expected, (home / "AGENTS.md").read_bytes())
            self.assertIsNotNone(self.host_binding(name, home))
            self.assertFalse((home / "agent-memory-sidecar" / "memory.sqlite").exists())
        saved = self.saved_state()
        self.assertEqual(str(self.source.resolve()), str(Path(saved["editable_source_root"]).resolve()))
        bindings_before = {name: self.host_binding(name, home) for name, home in (("codex", self.codex), ("pi", self.pi))}
        self.deploy()
        self.assertEqual(bindings_before, {name: self.host_binding(name, home) for name, home in (("codex", self.codex), ("pi", self.pi))})
        self.assertFalse((self.state / "instruction-sync-recovery.json").exists())

    def test_persisted_targets_and_editable_source_allow_path_free_repeat(self):
        self.deploy()
        with patch.dict(os.environ, {"CODEX_HOME": "", "PI_CODING_AGENT_DIR": ""}):
            plan = sync.synchronize(state_dir=self.state)
            result = sync.synchronize(state_dir=self.state, apply=True, plan_hash=plan["plan_hash"])
        self.assertEqual({"pi", "codex"}, {row["host"] for row in result["hosts"]})
        self.assertEqual(str(self.source.resolve()), str(Path(self.saved_state()["editable_source_root"]).resolve()))

    def test_remote_update_does_not_pull_active_checkout(self):
        self.deploy()
        old_commit = self.git(self.source, "rev-parse", "HEAD")
        writer = self.root / "writer"
        self.git(self.root, "clone", "--branch", "main", str(self.remote), str(writer))
        self.git(writer, "config", "user.name", "Fixture")
        self.git(writer, "config", "user.email", "fixture@example.invalid")
        expected = b"# Other workstation\nSame authority.\n"
        (writer / "global" / "AGENTS.md").write_bytes(expected)
        self.git(writer, "add", ".")
        self.git(writer, "commit", "-m", "other workstation")
        self.git(writer, "push")
        self.deploy()
        self.assertEqual(old_commit, self.git(self.source, "rev-parse", "HEAD"))
        self.assertEqual(expected, (self.pi / "AGENTS.md").read_bytes())

    def test_claude_requires_explicit_enrollment_and_exit_preserves_other_state(self):
        claude = self.root / "claude"
        claude.mkdir()
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude)}):
            self.assertEqual({"codex", "pi"}, {row["host"] for row in sync.synchronize(**self.kw)["hosts"]})
            self.deploy(claude_home=claude)
            self.assertEqual((self.source / "global" / "AGENTS.md").read_bytes(), (claude / "CLAUDE.md").read_bytes())

        settings = claude / "settings.json"
        settings.write_text('{"user":"content"}', encoding="utf-8")
        plan = sync.unenroll_claude(state_dir=self.state)
        result = sync.unenroll_claude(state_dir=self.state, apply=True, plan_hash=plan["plan_hash"])
        self.assertEqual("unenrolled", result["status"])
        self.assertFalse((claude / "CLAUDE.md").exists())
        self.assertEqual('{"user":"content"}', settings.read_text(encoding="utf-8"))
        self.assertIsNone(self.host_binding("claude", claude))

        # Second exit never removes user-created CLAUDE.md
        (claude / "CLAUDE.md").write_text("new user content", encoding="utf-8")
        with self.assertRaises(CoreError) as caught:
            sync.unenroll_claude(state_dir=self.state)
        self.assertEqual("instruction_host_not_enrolled", caught.exception.code)
        self.assertEqual("new user content", (claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_claude_exit_drift_and_write_failure_rollback(self):
        claude = self.root / "claude"
        claude.mkdir()
        self.deploy(claude_home=claude)
        target = claude / "CLAUDE.md"
        config = self.state / "instruction-sync.json"
        before_bytes = target.read_bytes()
        config_before = config.read_bytes()

        real_write = sync.atomic_write
        failed = False

        def fail_config_once(path, data, **kwargs):
            nonlocal failed
            if path == config and not failed:
                failed = True
                raise OSError("fixture config write failure")
            return real_write(path, data, **kwargs)

        plan = sync.unenroll_claude(state_dir=self.state)
        with patch.object(sync, "atomic_write", side_effect=fail_config_once):
            with self.assertRaises(OSError):
                sync.unenroll_claude(state_dir=self.state, apply=True, plan_hash=plan["plan_hash"])
        self.assertEqual(before_bytes, target.read_bytes())
        self.assertEqual(config_before, config.read_bytes())
        self.assertFalse((self.state / "instruction-sync-recovery.json").exists())

        target.write_text("user edit", encoding="utf-8")
        with self.assertRaises(CoreError) as caught:
            sync.unenroll_claude(state_dir=self.state)
        self.assertEqual("global_instruction_drift", caught.exception.code)

    def test_legacy_v2_sqlite_binding_admits_old_content_and_migrates_to_json(self):
        self.codex.mkdir()
        previous = (self.source / "global" / "AGENTS.md").read_bytes()
        (self.codex / "AGENTS.md").write_bytes(previous)
        _create_legacy_v2_store(
            self.codex / "agent-memory-sidecar" / "memory.sqlite",
            source_root=self.source,
            source_commit=self.git(self.source, "rev-parse", "HEAD"),
            digest=sync._hash(previous),
        )
        updated = self.publish()
        self.deploy()
        self.assertEqual(updated, (self.codex / "AGENTS.md").read_bytes())
        self.assertIn("codex", self.saved_state().get("bindings", {}))

    def test_antigravity_24kb_split_and_unenroll(self):
        ag = self.root / "antigravity"
        ag.mkdir()
        body = (
            b"# Charter\nUse evidence.\n\n"
            b"<!-- agent-memory:confirmed-rules:start -->\n"
            b"## Confirmed collaboration rules\n\n### rule_bb2cd7a163dc\n- When: When verifying.\n- Do: Verify through the real entrypoint.\n- Skip: Skip when synthetic.\n"
            b"<!-- agent-memory:confirmed-rules:end -->\n"
        )
        self.publish(body)
        enrolled = self.deploy(antigravity_home=ag)
        self.assertEqual(["codex", "pi", "antigravity"], [h["host"] for h in enrolled["hosts"]])
        r1 = (ag / "config" / "rules" / "01-global-charter.md").read_bytes()
        r2 = (ag / "config" / "rules" / "02-confirmed-rules.md").read_bytes()
        self.assertTrue(r1.startswith(b"---\ntrigger: always_on\n---\n\n# Charter\n"))
        self.assertTrue(r2.startswith(b"---\ntrigger: always_on\n---\n\n<!-- agent-memory:confirmed-rules:start -->\n"))

        preview = sync.unenroll_antigravity(antigravity_home=ag, state_dir=self.state)
        applied = sync.unenroll_antigravity(antigravity_home=ag, state_dir=self.state, apply=True, plan_hash=preview["plan_hash"])
        self.assertEqual("unenrolled", applied["status"])
        self.assertFalse((ag / "config" / "rules" / "01-global-charter.md").exists())
        self.assertFalse((ag / "config" / "rules" / "02-confirmed-rules.md").exists())

        oversized = b"# Charter\n" + (b"x" * 24_100) + b"\n"
        self.publish(oversized)
        with self.assertRaises(CoreError) as raised:
            sync.synchronize(**self.kw, antigravity_home=ag)
        self.assertEqual("antigravity_rule_size_exceeded", raised.exception.code)

    def test_drift_unpublished_dirty_override_and_deep_path_rollback(self):
        self.pi.mkdir()
        (self.pi / "AGENTS.override.md").write_bytes(b"")
        self.assert_error("instruction_target_shadowed")
        (self.pi / "AGENTS.override.md").unlink()

        (self.source / "untracked").write_text("dirty", encoding="utf-8")
        self.assert_error("instruction_source_dirty")
        (self.source / "untracked").unlink()

        (self.source / "global" / "AGENTS.md").write_bytes(b"# Local unpushed\n")
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-m", "unpushed")
        self.assert_error("instruction_source_unpublished")
        self.git(self.source, "reset", "--hard", "HEAD~1")

        pad_needed = max(12, 118 - len(str(self.root)))
        pad_seg = ("deep_" + "x" * max(0, pad_needed - 5))[:pad_needed]
        deep_opts = dict(
            source=self.source,
            codex_home=self.root / "deep_codex",
            pi_agent_dir=self.root / "deep_pi",
            state_dir=self.root / pad_seg / "state",
        )
        p1 = sync.synchronize(**deep_opts)
        self.assertTrue(sync.synchronize(**deep_opts, apply=True, plan_hash=p1["plan_hash"])["applied"])

        # Second target write failure rolls back first target cleanly
        self.publish(b"# Second update\n")
        p2 = sync.synchronize(**deep_opts)
        orig_write = sync.atomic_write
        failed = False

        def fail_pi(path, data, **kwargs):
            nonlocal failed
            if path == deep_opts["pi_agent_dir"] / "AGENTS.md" and not failed:
                failed = True
                raise OSError("simulated pi write failure")
            return orig_write(path, data, **kwargs)

        with patch.object(sync, "atomic_write", side_effect=fail_pi):
            with self.assertRaises(OSError):
                sync.synchronize(**deep_opts, apply=True, plan_hash=p2["plan_hash"])
        self.assertEqual(b"# Fixture rules\nUse evidence.\n", (deep_opts["codex_home"] / "AGENTS.md").read_bytes())
        self.assertFalse((deep_opts["state_dir"] / "instruction-sync-recovery.json").exists())


if __name__ == "__main__":
    unittest.main()

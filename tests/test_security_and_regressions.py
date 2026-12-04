from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_memory_sidecar import cli
from agent_memory_sidecar.codex_integration import doctor, setup
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.file_security import run_safe_git, safe_git_executable
from agent_memory_sidecar.identity import resolve_identity

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_release_artifacts  # noqa: E402


def _make_dir_alias(alias: Path, target: Path, testcase: unittest.TestCase) -> None:
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(alias), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            testcase.skipTest(f"directory junction unavailable: {proc.stderr or proc.stdout}")
        return
    try:
        alias.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        testcase.skipTest(f"directory symlink unavailable: {exc}")


class CliDailyOnlyAndReleaseVersionTests(unittest.TestCase):
    def test_cli_daily_only_unknown_command_returns_result_parser_error(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["setup"], daily_only=True)
        self.assertEqual(1, code)
        payload = json.loads(buf.getvalue())
        self.assertEqual("agent_memory_result_v1", payload["contract_version"])
        self.assertEqual("error", payload["status"])
        self.assertEqual("invalid_request", payload["error"]["code"])
        self.assertEqual("unknown command; expected rule or doctor", payload["error"]["message"])

    def test_retired_proposal_and_cutover_commands_are_rejected(self) -> None:
        for argv in (
            ["proposal", "create", "--source-event", "user_prompt:e", "--from-json", "{}"],
            ["maintenance", "core-cutover", "--dry-run"],
            ["rule", "deploy-bundle", "--from-json", "{}", "--approval-ref", "user_prompt:e"],
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = cli.main(argv)
            self.assertEqual(1, code, argv)
            payload = json.loads(buf.getvalue())
            self.assertEqual("invalid_request", payload["error"]["code"])

    def test_release_version_facts_detects_plugin_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp) / "repo"
            for rel in (
                "pyproject.toml",
                "src/agent_memory_sidecar/__init__.py",
                "plugins/agent-memory-sidecar/.codex-plugin/plugin.json",
                "plugins/agent-memory-sidecar/.claude-plugin/plugin.json",
                ".claude-plugin/marketplace.json",
                "COMPATIBILITY.md",
            ):
                dst = fake_root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / rel, dst)

            facts = build_release_artifacts.version_facts(fake_root)
            self.assertEqual({"core", "plugin"}, set(facts))

            claude_plugin = fake_root / "plugins/agent-memory-sidecar/.claude-plugin/plugin.json"
            data = json.loads(claude_plugin.read_text(encoding="utf-8"))
            data["version"] = "9.9.9"
            claude_plugin.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaisesRegex(build_release_artifacts.ReleaseError, "release_plugin_host_identity_mismatch"):
                build_release_artifacts.version_facts(fake_root)


class CoreSecurityAndPreflightRegressionTests(unittest.TestCase):
    def test_core_safe_git_rejects_workspace_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "workspace"
            bin_dir = ws / "evil-bin"
            (ws / ".git").mkdir(parents=True)
            bin_dir.mkdir(parents=True)
            exe_name = "git.exe" if os.name == "nt" else "git"
            evil_git = bin_dir / exe_name
            evil_git.write_bytes(b"#!/bin/sh\nexit 0\n")
            if os.name != "nt":
                evil_git.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}):
                self.assertIsNone(safe_git_executable(workspace=ws))
                with self.assertRaises(CoreError) as ctx:
                    run_safe_git(ws, "status")
                self.assertEqual("git_unavailable", ctx.exception.code)

    def test_core_setup_rejects_alias_codex_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_home = root / "real-home"
            real_home.mkdir()
            alias_home = root / "alias-home"
            _make_dir_alias(alias_home, real_home, self)
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(alias_home)}):
                with self.assertRaises(CoreError) as ctx:
                    setup(apply=False, identity=resolve_identity(str(root)))
                self.assertEqual("store_unsafe", ctx.exception.code)

    def test_setup_and_doctor_fail_closed_on_pending_rule_or_sync_transactions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            project.mkdir()
            codex_home = root / "codex"
            skills = root / "skills"
            fake_home = root / "home"
            fake_home.mkdir()
            env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
            env["CODEX_HOME"] = str(codex_home)
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch("agent_memory_sidecar.skill.default_user_skill_root", return_value=skills),
                mock.patch("agent_memory_sidecar.codex_integration.legacy_shared_skill_root", return_value=root / "legacy"),
            ):
                identity = resolve_identity(str(project))
                self.assertEqual("ok", setup(apply=True, identity=identity)["status"])

                # 1. Interrupted rule transaction journal beside memory.sqlite
                tx_root = codex_home / "agent-memory-sidecar" / "transactions"
                tx_root.mkdir(parents=True)
                # Non-directory stray file and retired .cleanup-tx_* must NOT falsely block setup/doctor.
                (tx_root / "note.txt").write_text("stray", encoding="utf-8")
                (tx_root / ".cleanup-tx_old").mkdir()
                self.assertEqual("ready", setup(apply=False, identity=identity)["status"])
                with mock.patch("agent_memory_sidecar.database.secure_store_location", side_effect=AssertionError("doctor must stay read-only")):
                    self.assertEqual("ok", doctor(identity=identity)["status"])

                tx_dir = tx_root / "tx_interrupted"
                tx_dir.mkdir(parents=True)
                (tx_dir / "manifest.json").write_text("{}", encoding="utf-8")
                with self.assertRaises(CoreError) as raised:
                    setup(apply=False, identity=identity)
                self.assertEqual("pending_transaction_present", raised.exception.code)
                with mock.patch("agent_memory_sidecar.database.secure_store_location", side_effect=AssertionError("doctor must stay read-only")):
                    report = doctor(identity=identity)
                self.assertEqual("error", report["status"])
                self.assertTrue(any(e["code"] == "pending_transaction_present" for e in report["errors"]))
                self.assertTrue((tx_dir / "manifest.json").is_file())
                shutil.rmtree(tx_root)

                # 2. Interrupted global instruction sync recovery journal
                sync_recovery = fake_home / ".agents" / "agent-memory" / "instruction-sync-recovery.json"
                sync_recovery.parent.mkdir(parents=True)
                sync_recovery.write_text("{}", encoding="utf-8")
                with self.assertRaises(CoreError) as raised_sync:
                    setup(apply=False, identity=identity)
                self.assertEqual("pending_transaction_present", raised_sync.exception.code)
                self.assertTrue(sync_recovery.is_file())

    def test_setup_directs_pre_core_v1_store_to_v080_two_hop_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex"
            store = codex_home / "agent-memory-sidecar" / "memory.sqlite"
            store.parent.mkdir(parents=True)
            with contextlib.closing(sqlite3.connect(store)) as con:
                con.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT)")
                con.commit()
            with (
                mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}),
                mock.patch.object(Path, "home", return_value=root / "empty-home"),
            ):
                with self.assertRaises(CoreError) as raised:
                    setup(apply=False, identity=resolve_identity(str(root)))
                self.assertEqual("migration_required", raised.exception.code)
                self.assertEqual("v0.8.0", raised.exception.details.get("upgrade_bridge"))


if __name__ == "__main__":
    unittest.main()

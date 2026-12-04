from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_memory_sidecar import __version__, cli
from agent_memory_sidecar.skill import CLI_ENTRY, RECEIPT_FILE, SKILL_NAME, install_skill


class CliAndPackageV3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "AGENTS.md").write_text("# Project\n", encoding="utf-8")
        self.codex = self.root / "codex"
        self.state = self.root / "state"
        self.env = mock.patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(self.codex),
                "AGENT_MEMORY_STATE_DIR": str(self.state),
                "AGENT_MEMORY_SKILL_ROOT": str(self.root / "shared-skills"),
                "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def _run_cli(self, argv: list[str], *, daily_only: bool = False) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--cwd", str(self.project), *argv], daily_only=daily_only)
        return code, buf.getvalue()

    def test_cli_rule_plan_apply_list_revoke_and_human_output(self) -> None:
        payload = json.dumps(
            {
                "trigger": "When updating schemas.",
                "action": "Update interface docs before coding.",
                "skip_boundary": "Skip for typo fixes.",
                "scope": "project",
                "why": "Contract-first engineering.",
                "evidence": "Observed in PR.",
                "instruction_target": "project_agents",
            }
        )
        rc, out = self._run_cli(["rule", "plan", "--from-json", payload])
        self.assertEqual(0, rc, out)
        plan_env = json.loads(out)
        plan_hash = plan_env["data"]["plan_hash"]
        self.assertEqual(64, len(plan_hash))

        rc_h, human_out = self._run_cli(["rule", "plan", "--from-json", payload, "--format", "human"])
        self.assertEqual(0, rc_h)
        self.assertIn("Plan hash:", human_out)
        self.assertIn("8,192 B", human_out)

        rc_app, app_out = self._run_cli(["rule", "apply", "--from-json", payload, "--plan-hash", plan_hash])
        self.assertEqual(0, rc_app, app_out)
        rule_id = json.loads(app_out)["data"]["rule"]["id"]

        rc_list, list_out = self._run_cli(["rule", "list", "--target", "project_agents"], daily_only=True)
        self.assertEqual(0, rc_list)
        self.assertEqual(1, len(json.loads(list_out)["data"]["rules"]))

        rc_rp, rp_out = self._run_cli(["rule", "plan", "--revoke", rule_id])
        self.assertEqual(0, rc_rp)
        rev_hash = json.loads(rp_out)["data"]["plan_hash"]

        rc_rev, rev_out = self._run_cli(["rule", "revoke", rule_id, "--plan-hash", rev_hash])
        self.assertEqual(0, rc_rev, rev_out)
        self.assertEqual("revoked", json.loads(rev_out)["data"]["action"])

    def test_installed_lly_memory_skill_has_receipt_and_runs_self_contained_without_pythonpath(self) -> None:
        skills_root = self.root / "skills"
        plan = install_skill(root=skills_root, source_commit="a" * 40, release_tag=f"v{__version__}")
        self.assertEqual(skills_root / SKILL_NAME, plan.path)
        receipt = json.loads((plan.path / RECEIPT_FILE).read_text(encoding="utf-8"))
        self.assertEqual("lly-memory", receipt["skill"])
        self.assertEqual(__version__, receipt["skill_version"])
        self.assertIn("SKILL.md", receipt["files"])
        self.assertIn("agents/openai.yaml", receipt["files"])

        entry = plan.path / CLI_ENTRY
        clean_env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
        proc = subprocess.run(
            [sys.executable, "-B", "-S", str(entry), "--cwd", str(self.project), "rule", "list"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=clean_env,
            timeout=20,
            check=False,
        )
        self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)
        envelope = json.loads(proc.stdout)
        self.assertEqual("rule.list", envelope["operation"])
        self.assertEqual("ok", envelope["status"])

    @unittest.skipUnless(os.name == "nt", "Windows ACL inheritance check")
    def test_windows_skill_install_preserves_parent_inherited_acls(self) -> None:
        skills_root = self.root / "win-skills"
        skills_root.mkdir()
        subprocess.run(
            ["icacls", str(skills_root), "/grant", "*S-1-5-32-545:(OI)(CI)(RX)"],
            check=True,
            capture_output=True,
        )
        install_skill(root=skills_root)
        icacls = subprocess.run(
            ["icacls", str(skills_root / SKILL_NAME / "SKILL.md")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        self.assertIn("(I)", icacls.stdout)
        self.assertNotIn("OWNER RIGHTS:(OI)(CI)(F)", icacls.stdout)


if __name__ == "__main__":
    unittest.main()

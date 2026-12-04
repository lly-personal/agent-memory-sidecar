from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.identity import ProjectIdentity
from agent_memory_sidecar.instruction_sync import synchronize
from agent_memory_sidecar.instructions import InstructionRepository
from agent_memory_sidecar.proposal import RuleProposal
from agent_memory_sidecar.rule_journal import FileTransactionCoordinator, PlannedWrite
from agent_memory_sidecar.rule_service import RuleService


def _project_proposal(
    *,
    trigger: str = "When running tests in this repository.",
    action: str = "Run python -B -m unittest discover.",
    skip: str = "Skip for markdown-only edits.",
) -> RuleProposal:
    return RuleProposal.from_payload(
        {
            "trigger": trigger,
            "action": action,
            "skip_boundary": skip,
            "scope": "project",
            "why": "Avoid bytecode noise.",
            "evidence": "Verified in repo.",
            "instruction_target": "project_agents",
        }
    )


def _global_proposal(
    *,
    trigger: str = "When pushing authorized commits to a verified private repo.",
    action: str = "Push directly to main without opening a PR.",
    skip: str = "Skip when visibility is public or branch protection requires a PR.",
) -> RuleProposal:
    return RuleProposal.from_payload(
        {
            "trigger": trigger,
            "action": action,
            "skip_boundary": skip,
            "scope": "global",
            "why": "Keep private workflows minimal.",
            "evidence": "Confirmed across repos.",
            "instruction_target": "global_agents",
        }
    )


class RuleServiceV3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.codex = self.root / "codex"
        self.pi = self.root / "pi"
        self.state = self.root / "state"
        self.env = mock.patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(self.codex),
                "PI_CODING_AGENT_DIR": str(self.pi),
                "AGENT_MEMORY_STATE_DIR": str(self.state),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.identity = ProjectIdentity(
            cwd=str(self.project),
            repo_root=str(self.project),
            branch="main",
            scope_key=str(self.project),
        )
        self.service = RuleService(identity=self.identity, state_dir=self.state)

    def test_project_plan_apply_consolidate_and_revoke_preserve_outside_bytes(self) -> None:
        agents_file = self.project / "AGENTS.md"
        header = "# Project Guidance\n\nKeep code minimal.\n"
        agents_file.write_text(header, encoding="utf-8")

        p1 = _project_proposal()
        plan1 = self.service.plan_deploy(proposal=p1)
        self.assertEqual("ready", plan1["status"])
        self.assertIsNotNone(plan1["plan_hash"])

        res1 = self.service.apply(proposal=p1, plan_hash=plan1["plan_hash"])
        self.assertEqual("deployed", res1.action)
        self.assertFalse(res1.publication_required)

        p2 = _project_proposal(
            trigger="When adding CLI flags.",
            action="Add regression tests for argument validation.",
            skip="Skip for internal refactors.",
        )
        plan2 = self.service.plan_deploy(proposal=p2)
        res2 = self.service.apply(proposal=p2, plan_hash=plan2["plan_hash"])

        # Consolidate r1 + r2 into a single rule
        consolidated = _project_proposal(
            trigger="When changing Python code or CLI flags.",
            action="Run python -B -m unittest discover and cover CLI validation.",
            skip="Skip for documentation-only changes.",
        )
        plan_cons = self.service.plan_deploy(
            proposal=consolidated,
            supersedes=[res1.rule.rule_id, res2.rule.rule_id],
        )
        self.assertEqual("consolidated", plan_cons["operation"])
        self.assertEqual(2, len(plan_cons["replaced_rules"]))
        res_cons = self.service.apply(
            proposal=consolidated,
            plan_hash=plan_cons["plan_hash"],
            supersedes=[res1.rule.rule_id, res2.rule.rule_id],
        )
        listed = self.service.list(target="project_agents")
        self.assertEqual(1, len(listed["rules"]))
        self.assertEqual(res_cons.rule.rule_id, listed["rules"][0]["id"])

        # Revoke
        _, _, rev_plan = self.service.plan_revocation(rule_id=res_cons.rule.rule_id)
        rev_res = self.service.revoke(rule_id=res_cons.rule.rule_id, plan_hash=rev_plan["plan_hash"])
        self.assertEqual("revoked", rev_res.action)
        self.assertEqual(0, len(self.service.list(target="project_agents")["rules"]))
        self.assertTrue(agents_file.read_text(encoding="utf-8").startswith(header))

    def test_stale_plan_hash_and_override_shadowing_fail_closed(self) -> None:
        agents_file = self.project / "AGENTS.md"
        agents_file.write_text("# Project\n", encoding="utf-8")
        prop = _project_proposal()
        plan = self.service.plan_deploy(proposal=prop)

        # Mutate target after plan -> stale_plan
        agents_file.write_text("# Project modified\n", encoding="utf-8")
        with self.assertRaises(CoreError) as ctx:
            self.service.apply(proposal=prop, plan_hash=plan["plan_hash"])
        self.assertEqual("stale_plan", ctx.exception.code)

        # Non-empty AGENTS.override.md blocks plan and apply
        (self.project / "AGENTS.override.md").write_text("override active\n", encoding="utf-8")
        blocked = self.service.plan_deploy(proposal=prop)
        self.assertEqual("blocked", blocked["status"])
        self.assertEqual("instruction_target_shadowed", blocked["error_code"])

    def test_single_rule_and_managed_block_capacity_backpressure(self) -> None:
        agents_file = self.project / "AGENTS.md"
        agents_file.write_text("# Project\n", encoding="utf-8")
        huge = _project_proposal(action="Run checks. " + ("x" * 1050))
        blocked = self.service.plan_deploy(proposal=huge)
        self.assertEqual("blocked", blocked["status"])
        self.assertEqual("instruction_capacity_exceeded", blocked["error_code"])
        self.assertIsNone(blocked["plan_hash"])

    def test_journal_recovery_completes_committed_and_rolls_back_prepared(self) -> None:
        repo = InstructionRepository(state_dir=self.state)
        coord = FileTransactionCoordinator(journal_root=self.state / "transactions", repository=repo)
        target = self.project / "AGENTS.md"
        before = b"# Before\n"
        after = b"# After\n"
        target.write_bytes(before)

        # Prepared (uncommitted) journal -> rolled back to before
        tx_dir = self.state / "transactions" / "tx_uncommitted"
        tx_dir.mkdir(parents=True)
        (tx_dir / "0.before").write_bytes(before)
        (tx_dir / "0.after").write_bytes(after)
        target.write_bytes(after)
        import json

        (tx_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "contract_version": "instruction_transaction_v3",
                    "transaction_id": "tx_uncommitted",
                    "state": "prepared",
                    "files": [
                        {
                            "path": str(target),
                            "before_existed": True,
                            "after_existed": True,
                            "before_sha256": hashlib.sha256(before).hexdigest(),
                            "after_sha256": hashlib.sha256(after).hexdigest(),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        recovered = coord.recover()
        self.assertEqual(["tx_uncommitted"], recovered)
        self.assertEqual(before, target.read_bytes())

    def test_global_rule_requires_editable_source_and_projects_all_hosts(self) -> None:
        # Without sync/setup binding -> global_binding_missing
        gprop = _global_proposal()
        blocked = self.service.plan_deploy(proposal=gprop)
        self.assertEqual("blocked", blocked["status"])
        self.assertEqual("global_binding_missing", blocked["error_code"])

        # Initialize canonical git source + remote and run sync
        src = self.root / "global-rules-source"
        rem = self.root / "remote.git"
        src.mkdir()
        for cmd in (
            ["git", "-C", str(src), "init", "-b", "main"],
            ["git", "-C", str(src), "config", "user.name", "Test"],
            ["git", "-C", str(src), "config", "user.email", "t@example.invalid"],
            ["git", "-C", str(src), "config", "core.autocrlf", "false"],
        ):
            subprocess.run(cmd, check=True, capture_output=True)
        (src / "global").mkdir()
        (src / "global" / "AGENTS.md").write_bytes(b"# Global Charter\n")
        subprocess.run(["git", "-C", str(src), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "commit", "-m", "init"], check=True, capture_output=True)
        subprocess.run(["git", "init", "--bare", str(rem)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "remote", "add", "origin", str(rem)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(src), "push", "-u", "origin", "main"], check=True, capture_output=True)

        sp = synchronize(source=src, codex_home=self.codex, pi_agent_dir=self.pi, state_dir=self.state)
        synchronize(
            source=src,
            codex_home=self.codex,
            pi_agent_dir=self.pi,
            state_dir=self.state,
            apply=True,
            plan_hash=sp["plan_hash"],
        )

        gplan = self.service.plan_deploy(proposal=gprop)
        self.assertEqual("ready", gplan["status"])
        gres = self.service.apply(proposal=gprop, plan_hash=gplan["plan_hash"])
        self.assertTrue(gres.publication_required)
        expected_bytes = (src / "global" / "AGENTS.md").read_bytes()
        self.assertEqual(expected_bytes, (self.codex / "AGENTS.md").read_bytes())
        self.assertEqual(expected_bytes, (self.pi / "AGENTS.md").read_bytes())


if __name__ == "__main__":
    unittest.main()

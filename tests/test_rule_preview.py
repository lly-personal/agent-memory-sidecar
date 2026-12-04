from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agent_memory_sidecar import cli
from agent_memory_sidecar.instructions import (
    ConfirmedRule,
    MAX_MANAGED_BLOCK_BYTES,
    MAX_RENDERED_RULE_BYTES,
    managed_block_bytes,
)
from agent_memory_sidecar.proposal import RuleProposal
from agent_memory_sidecar.rule_preview import PLAN_CONTRACT, plan_revoke, plan_rule


def _proposal(
    *,
    trigger: str = "When validating changes.",
    action: str = "Verify through the actual entrypoint.",
    skip_boundary: str = "Skip unrelated work.",
    scope: str = "project",
    target: str = "project_agents",
) -> RuleProposal:
    return RuleProposal.from_payload(
        {
            "trigger": trigger,
            "action": action,
            "skip_boundary": skip_boundary,
            "scope": scope,
            "why": "Avoid repeated drift.",
            "evidence": "Observed mismatch.",
            "instruction_target": target,
        }
    )


class RulePlanTests(unittest.TestCase):
    def test_plan_rule_returns_unified_diff_budget_bar_and_no_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "AGENTS.md"
            original = b"# Project guidance\n\nKeep outside intact.\n"
            target.write_bytes(original)
            result = plan_rule(proposal=_proposal(), target_file=target)
            self.assertEqual(PLAN_CONTRACT, result["contract_version"])
            self.assertEqual("ready", result["status"])
            self.assertEqual("deployed", result["operation"])
            self.assertIn("+++ b/AGENTS.md", result["diff"])
            self.assertIn("+- Do: Verify through the actual entrypoint.", result["diff"])
            self.assertIn("/ 8,192 B", result["budget_bar"])
            self.assertEqual(0, result["before_bytes"])
            self.assertGreater(result["projected_bytes"], 0)
            self.assertEqual(MAX_MANAGED_BLOCK_BYTES, result["budget_bytes"])
            self.assertEqual(original, target.read_bytes())

    def test_plan_rule_consolidate_lists_all_replaced_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "AGENTS.md"
            r1 = ConfirmedRule.from_proposal(_proposal(action="First check."))
            r2 = ConfirmedRule.from_proposal(_proposal(action="Second check."))
            target.write_bytes(managed_block_bytes((r1, r2), newline="\n"))
            merged = _proposal(action="Combined first and second check.")
            result = plan_rule(proposal=merged, target_file=target, supersedes=[r1.rule_id, r2.rule_id])
            self.assertEqual("ready", result["status"])
            self.assertEqual("consolidated", result["operation"])
            self.assertEqual({r1.rule_id, r2.rule_id}, {item["id"] for item in result["replaced_rules"]})
            self.assertIn(f"-### {r1.rule_id}", result["diff"])
            self.assertIn(f"-### {r2.rule_id}", result["diff"])
            self.assertIn("+- Do: Combined first and second check.", result["diff"])

    def test_plan_rule_blocks_over_rule_and_managed_block_capacity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "AGENTS.md"
            target.write_bytes(b"# Project\n")
            oversized = _proposal(action="A" * (MAX_RENDERED_RULE_BYTES + 10))
            blocked = plan_rule(proposal=oversized, target_file=target)
            self.assertEqual("blocked", blocked["status"])
            self.assertEqual("instruction_capacity_exceeded", blocked["error_code"])
            self.assertIsNone(blocked["target_after_sha256"])
            self.assertEqual("", blocked["diff"])
            self.assertTrue(blocked["capacity"]["rules"][0]["exceeded"])

    def test_plan_revoke_shows_exact_removal_diff_and_cli_human_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            target = project / "AGENTS.md"
            rule = ConfirmedRule.from_proposal(_proposal())
            target.write_bytes(b"# Keep\n\n" + managed_block_bytes((rule,), newline="\n"))
            rev = plan_revoke(rule_id=rule.rule_id, target_file=target, target="project_agents")
            self.assertEqual("ready", rev["status"])
            self.assertEqual("revoked", rev["operation"])
            self.assertEqual(0, rev["projected_bytes"])
            self.assertIn(f"-### {rule.rule_id}", rev["diff"])
            self.assertEqual([rule.to_dict()], rev["replaced_rules"])

            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli.main(["--cwd", str(project), "rule", "plan", "--revoke", rule.rule_id, "--format", "human"])
            self.assertEqual(0, rc, out.getvalue())
            self.assertIn("Plan: revoked (ready)", out.getvalue())
            self.assertIn("Replaced rules:", out.getvalue())
            self.assertIn(f"-### {rule.rule_id}", out.getvalue())

            # Global --format position before subcommand must also work.
            out_prefix = io.StringIO()
            with redirect_stdout(out_prefix):
                rc_prefix = cli.main(["--cwd", str(project), "--format", "human", "rule", "plan", "--revoke", rule.rule_id])
            self.assertEqual(0, rc_prefix, out_prefix.getvalue())
            self.assertIn("Plan: revoked (ready)", out_prefix.getvalue())

    def test_plan_rule_handles_file_without_trailing_newline_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "AGENTS.md"
            target.write_bytes(b"Project policy")
            planned = plan_rule(proposal=_proposal(), target_file=target)
            self.assertEqual("ready", planned["status"])
            self.assertNotIn("-Project policy+Project policy", planned["diff"])
            self.assertIn("\\ No newline at end of file", planned["diff"])


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest
from pathlib import Path

from agent_memory_sidecar.skill import canonical_openai_yaml, canonical_skill_markdown


ROOT = Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def test_active_specs_describe_v3_core_digest_and_sync_without_retired_ceremonies(self) -> None:
        specs = "\n".join(
            (ROOT / "docs" / "specs" / name).read_text(encoding="utf-8")
            for name in ("axioms.md", "topology.md", "interface.md")
        )
        self.assertIn("agent-memory sync", specs)
        self.assertIn("agent-memory digest", specs)
        self.assertIn("agent-memory rule plan", specs)
        self.assertIn("agent-memory rule apply", specs)
        self.assertIn("agent-memory rule revoke", specs)
        self.assertIn("--plan-hash", specs)
        self.assertIn("lly-memory", specs)
        self.assertIn("pending_transaction_present", specs)
        self.assertNotIn("agent-memory remember", specs)
        self.assertNotIn("agent-memory forget", specs)

    def test_tracked_lly_memory_skill_matches_embedded_canonical_package_bytes(self) -> None:
        skill_md = (ROOT / "skills" / "lly-memory" / "SKILL.md").read_text(encoding="utf-8")
        openai_yaml = (ROOT / "skills" / "lly-memory" / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertEqual(canonical_skill_markdown(), skill_md)
        self.assertEqual(canonical_openai_yaml(), openai_yaml)

    def test_retired_production_modules_and_satellites_are_absent(self) -> None:
        package = ROOT / "src" / "agent_memory_sidecar"
        for name in (
            "ambient_capability.py",
            "authorization.py",
            "database.py",
            "event_policy.py",
            "installation.py",
            "runtime_hook.py",
            "runtime_ledger.py",
            "runtime_package.py",
            "runtime_selftest.py",
            "store_lifecycle.py",
            "core_cutover.py",
            "store.py",
            "release_evidence.py",
            "codex_rollout.py",
            "candidate_quality.py",
            "clean_store_rotation.py",
            "hook_probe.py",
            "skill_impact.py",
            "codex.py",
            "codex_host.py",
            "device_bootstrap.py",
            "hook_transport.py",
            "memory_payload.py",
            "portable_instructions.py",
            "session.py",
        ):
            self.assertFalse((package / name).exists(), name)
        for retired_path in (
            "skills/global-owner-scout",
            "skills/agent-memory-workstation-bootstrap",
            "plugins/agent-memory-sidecar/skills/engineering-contract-review",
            ".agents/skills/agent-memory-bootstrap-anchor",
            "scripts/deploy_multihost.py",
        ):
            self.assertFalse((ROOT / retired_path).exists(), retired_path)

    def test_every_root_contract_is_active(self) -> None:
        active = {
            "README.md",
            "agent-memory-core-v1.md",
            "global-instruction-sync-v1.md",
            "public-distribution-v1.md",
            "public-authority-cutover-v1.md",
            "release-promotion-v1.md",
        }
        actual = {path.name for path in (ROOT / "specs").glob("*.md")}
        self.assertEqual(active, actual)

    def test_release_promotion_contract_binds_plan_and_terminal_readback(self) -> None:
        contract = (ROOT / "specs" / "release-promotion-v1.md").read_text(encoding="utf-8")
        self.assertIn("Status: Accepted", contract)
        self.assertIn("agent_memory_release_promotion_plan_v1", contract)
        self.assertIn("agent_memory_release_promotion_receipt_v1", contract)
        self.assertIn("plan_hash", contract)
        self.assertIn("non-draft", contract)
        self.assertIn("immutable", contract)

    def test_public_distribution_and_authority_contracts_are_fail_closed(self) -> None:
        dist = (ROOT / "specs" / "public-distribution-v1.md").read_text(encoding="utf-8")
        self.assertIn("Status: Accepted", dist)
        self.assertIn("agent_memory_source_manifest_v1", dist)
        self.assertIn("release_resolution_blocked", dist)
        self.assertIn("public_export_blocked", dist)

        auth = (ROOT / "specs" / "public-authority-cutover-v1.md").read_text(encoding="utf-8")
        self.assertIn("Status: Accepted", auth)
        self.assertIn("Exactly one repository", auth)
        self.assertIn("agent_memory_public_authority_v1", auth)

    def test_v2_and_v3_ablation_adrs_are_accepted_and_installer_is_thin(self) -> None:
        adr85 = (ROOT / "docs/decisions/0085-v2-ablation-and-core-convergence.zh.md").read_text(encoding="utf-8")
        self.assertIn("Status: accepted", adr85)
        self.assertIn("v0.8.0", adr85)
        adr86 = (ROOT / "docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md").read_text(encoding="utf-8")
        self.assertIn("状态：Accepted", adr86)
        self.assertIn("lly-memory", adr86)
        installer = ROOT / "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py"
        self.assertTrue(installer.is_file())
        self.assertLessEqual(len(installer.read_text(encoding="utf-8").splitlines()), 200)


if __name__ == "__main__":
    unittest.main()

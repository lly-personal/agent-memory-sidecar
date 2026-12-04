from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from agent_memory_sidecar.database import CoreDatabase
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.identity import ProjectIdentity
from agent_memory_sidecar.installation import InstallationRegistry
from agent_memory_sidecar.instructions import (
    ConfirmedRule,
    DocumentSnapshot,
    InstructionRepository,
    MAX_MANAGED_BLOCK_BYTES,
    MAX_RENDERED_RULE_BYTES,
    managed_block_bytes,
    plan_replace,
    render_rule,
)
from agent_memory_sidecar.proposal import RuleProposal
from agent_memory_sidecar.rule_service import RuleService
from agent_memory_sidecar.rule_preview import preview_rule
from agent_memory_sidecar.runtime_ledger import RuntimeLedger
from agent_memory_sidecar.skill import build_skill_files


class RuleServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.codex = self.root / "codex"
        self.codex.mkdir()
        self.store = self.root / "memory.sqlite"
        self.identity = ProjectIdentity(
            cwd=str(self.project),
            repo_root=str(self.project),
            branch="main",
            scope_key=str(self.project.resolve()),
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_project_deploy_list_and_revoke_use_actual_target(self) -> None:
        original = b"# User-owned guidance\r\n\r\n- Keep this byte-for-byte.\r\n"
        target = self.project / "AGENTS.md"
        target.write_bytes(original)
        with self._database() as db:
            service = self._service(db)
            proposal = _proposal()
            deploy_ref = self._prompt(db, "remember")
            result = service.deploy(
                proposal=proposal,
                approval_ref=deploy_ref,
            )
            self.assertEqual(result.action, "deployed")
            self.assertFalse(result.publication_required)
            self.assertTrue(result.plans[0].outside_unchanged)
            self.assertIn(original, target.read_bytes())
            listing = service.list()
            self.assertEqual(listing["state_counts"]["生效中"], 1)
            rule_id = listing["rules"][0]["id"]
            revoke_ref = self._prompt(db, "revoke")
            revoked = service.revoke(
                rule_id=rule_id,
                approval_ref=revoke_ref,
            )
            self.assertEqual(revoked.action, "revoked")
            self.assertEqual(service.list()["rules"], [])
            self.assertEqual(target.read_bytes(), original)

    def test_rule_list_reports_capacity_for_both_actual_targets(self) -> None:
        target = self.project / "AGENTS.md"
        target.write_bytes(b"# Project\r\n")
        with self._database() as db:
            service = self._service(db)
            service.deploy(
                proposal=_proposal(),
                approval_ref=self._prompt(db, "remember"),
            )
            listing = service.list()
        capacities = {
            item["instruction_target"]: item
            for item in listing["targets"]
        }
        project = capacities["project_agents"]
        self.assertEqual(project["managed_block_budget_bytes"], 8192)
        self.assertEqual(
            project["remaining_bytes"],
            8192 - project["managed_block_bytes"],
        )
        self.assertEqual(project["document_bytes"], len(target.read_bytes()))
        self.assertEqual(project["rule_count"], 1)
        self.assertEqual(
            capacities["global_agents"]["managed_block_bytes"],
            0,
        )

    def test_owner_routing_consolidation_preserves_obligations_and_matches_preflight(self) -> None:
        obligations = [
            RuleProposal.from_payload({**_proposal().to_dict(),
                "trigger": "When presenting module configuration comparisons.",
                "action": "Preserve complete module and data names; distinguish current, suggested and pending values.",
                "skip_boundary": "Skip comparisons without a proposed change; do not abbreviate identifiers."}),
            RuleProposal.from_payload({**_proposal().to_dict(),
                "trigger": "When reviewing Owner decisions.",
                "action": "Explain real differences and keep unknown decisions explicitly pending.",
                "skip_boundary": "Do not infer approval from a default; skip tasks without an Owner decision."}),
        ]
        old = [ConfirmedRule.from_proposal(item) for item in obligations]
        untouched = ConfirmedRule.from_proposal(_proposal(action="Preserve unrelated approved behavior."))
        target = self.project / "AGENTS.md"
        outside = b"# Independent user guidance\r\n\r\n"
        target.write_bytes(outside + managed_block_bytes((old[0], untouched, old[1]), newline="\r\n"))
        owner = self.project / "docs/specs/interface.md"
        owner.parent.mkdir(parents=True)
        # Ordinary authorized project work retains each exact obligation, trigger and exception.
        owner_body = ("# Interface\n\n## Module review\n\n" +
                      "\n\n".join(render_rule(rule, newline="\n") for rule in old) + "\n").encode()
        owner.write_bytes(owner_body)
        routing = RuleProposal.from_payload({**_proposal().to_dict(),
            "trigger": "When presenting module configuration comparisons or reviewing Owner decisions.",
            "action": "Read and apply docs/specs/interface.md#module-review before presenting the review.",
            "skip_boundary": "Apply each obligation only under its recorded trigger and exception; skip other work."})
        supersedes = [rule.rule_id for rule in old]
        with self._database() as db:
            service = self._service(db)
            before = service.repository.read_target(target="project_agents", identity=self.identity)
            receipt = preview_rule(proposal=routing, target_file=target, supersedes=supersedes)
            self.assertEqual(receipt["status"], "ready")
            self.assertEqual(receipt["supersedes"], sorted(supersedes))
            self.assertEqual(target.read_bytes(), before.data)
            self.assertEqual(db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0], 0)
            result = service.deploy(proposal=routing, supersedes=supersedes,
                                    approval_ref=self._prompt(db, "Consolidate the exact routed obligations."))
            self.assertEqual(result.action, "consolidated")
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), receipt["target_after_sha256"])
            self.assertEqual(result.plans[0].to_dict()["after_sha256"], "sha256:" + receipt["target_after_sha256"])
            after = service.repository.read_target(target="project_agents", identity=self.identity)
            route = ConfirmedRule.from_proposal(routing)
            self.assertEqual(after.rules, (route, untouched))
            self.assertEqual(after.outside, before.outside)
            self.assertIn(render_rule(untouched, newline="\r\n").encode(), target.read_bytes())
            self.assertEqual(owner.read_bytes(), owner_body)
            for rule in old:
                self.assertIn(render_rule(rule, newline="\n").encode(), owner.read_bytes())
            service.revoke(rule_id=route.rule_id, approval_ref=self._prompt(db, "Revoke the routing entry."))
            revoked = service.repository.read_target(target="project_agents", identity=self.identity)
            self.assertEqual(revoked.rules, (untouched,))
            self.assertEqual(revoked.outside, before.outside)
            self.assertEqual(owner.read_bytes(), owner_body)

    def test_both_capacity_failures_match_preview_without_consuming_approval(self) -> None:
        rules = tuple(ConfirmedRule.from_proposal(_proposal(action=f"{index} " + "x" * 850)) for index in range(7))
        target = self.project / "AGENTS.md"
        before = managed_block_bytes(rules, newline="\r\n")
        target.write_bytes(before)
        proposed = _proposal(action="保留全部条件与例外😀" * 100)
        preview = preview_rule(proposal=proposed, target_file=target)
        self.assertEqual(preview["status"], "blocked")
        with self._database() as db:
            service = self._service(db)
            approval = self._prompt(db, "Remember the exact agreed behavior.")
            with self.assertRaises(CoreError) as caught:
                service.deploy(proposal=proposed, approval_ref=approval)
            self.assertEqual(caught.exception.code, "instruction_capacity_exceeded")
            self.assertEqual(caught.exception.details["capacity"], preview["capacity"])
            self.assertTrue(preview["capacity"]["managed_block"]["exceeded"])
            self.assertTrue(any(item["exceeded"] for item in preview["capacity"]["rules"]))
            self.assertEqual(db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0], 0)
            self.assertEqual(target.read_bytes(), before)

    def test_target_scoped_list_is_not_blocked_by_unrelated_invalid_target(self) -> None:
        (self.codex / "AGENTS.md").write_bytes(b"# Global owner\n")
        (self.project / "AGENTS.md").write_text(
            "<!-- agent-memory:confirmed-rules:start -->\n"
            "## Confirmed collaboration rules\n\n"
            "### rule_000000000000\n"
            "- When: Invalid project rule.\n"
            "- Do: Fail parsing.\n"
            "- Skip: Never.\n"
            "<!-- agent-memory:confirmed-rules:end -->\n",
            encoding="utf-8",
        )
        with self._database() as db:
            service = self._service(db)
            scoped = service.list(target="global_agents")
            self.assertEqual(len(scoped["targets"]), 1)
            self.assertEqual(
                scoped["targets"][0]["instruction_target"],
                "global_agents",
            )
            with self.assertRaises(CoreError):
                service.list()

    def test_approval_aliases_and_legacy_hashes_cannot_reuse_one_event(self) -> None:
        with self._database() as db:
            service = self._service(db)
            approval = self._prompt(db, "remember")
            service.deploy(proposal=_proposal(), approval_ref=approval)
            target = self.project / "AGENTS.md"
            before = target.read_bytes()
            # A pre-fix Store may contain a noncanonical hash for this event.
            db.conn.execute(
                "UPDATE approval_consumptions SET approval_ref_sha256 = ?",
                (hashlib.sha256(f" {approval} ".encode()).hexdigest(),),
            )
            for alias in (approval, f" {approval} ", approval.replace(":", ": ", 1)):
                with self.subTest(alias=alias):
                    with self.assertRaises(CoreError) as caught:
                        service.deploy(proposal=_proposal(action="A different rule."), approval_ref=alias)
                    self.assertEqual(caught.exception.code, "approval_invalid")
                    self.assertEqual(before, target.read_bytes())
            self.assertEqual(1, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_consumption_rechecks_event_after_two_validations(self) -> None:
        with self._database() as db:
            service = self._service(db)
            ref = self._prompt(db, "remember")
            first = service.authorization.validate(approval_ref=ref, identity=self.identity)
            second = service.authorization.validate(approval_ref=f" {ref} ", identity=self.identity)
            with db.transaction():
                service.authorization.consume(approval=first, operation="test", request_sha256=None,
                                              result_rule_id=None, transaction_id=None)
            with self.assertRaises(CoreError), db.transaction():
                service.authorization.consume(approval=second, operation="test", request_sha256=None,
                                              result_rule_id=None, transaction_id=None)
            self.assertEqual(1, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_scoped_list_never_recovers_an_uncommitted_project_journal(self) -> None:
        with self._database() as db:
            service = self._service(db)
            plan = service._deploy_plans(proposal=_proposal(), supersedes=())
            journal = service.coordinator._write_journal(transaction_id="tx_read_only", plans=plan,
                                                         source_event_id=self._prompt(db, "interrupted").split(":", 1)[1])
            plan[0].path.write_bytes(plan[0].after)
            before = {p.name: p.read_bytes() for p in journal.iterdir()}
            service.list(target="global_agents")
            self.assertEqual(plan[0].after, plan[0].path.read_bytes())
            self.assertEqual(before, {p.name: p.read_bytes() for p in journal.iterdir()})
            self.assertEqual(0, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_post_commit_cleanup_error_preserves_result_and_reports_commit(self) -> None:
        with self._database() as db:
            service = self._service(db)
            ref = self._prompt(db, "remember")
            with patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=PermissionError("busy")):
                with self.assertRaises(CoreError) as caught:
                    service.deploy(proposal=_proposal(), approval_ref=ref)
            self.assertEqual("instruction_cleanup_required", caught.exception.code)
            for field in ("operation_committed", "approval_consumed", "recovery_required"):
                self.assertIs(True, caught.exception.details[field])
            after = (self.project / "AGENTS.md").read_bytes()
            self.assertEqual(1, service.list(target="project_agents")["state_counts"]["生效中"])
            self.assertEqual(1, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])
            with self.assertRaises(CoreError):
                service.deploy(proposal=_proposal(), approval_ref=ref)
            service.coordinator.recover()
            self.assertEqual(after, (self.project / "AGENTS.md").read_bytes())
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_authorized_global_deploy_recovers_before_parity_planning(self) -> None:
        source_root = self.root / "global-source"
        source_file = source_root / "global" / "AGENTS.md"
        source_file.parent.mkdir(parents=True)
        source_file.write_bytes(b"# Global\n")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source_file.read_bytes())
        digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(source_root=source_root, source_commit="a" * 40,
                                                    source_file_sha256=digest, target_file_sha256=digest)
            service = self._service(db)
            proposal = _proposal(scope="global", target="global_agents")
            plans = service._deploy_plans(proposal=proposal, supersedes=())
            journal = service.coordinator._write_journal(transaction_id="tx_interrupted_global", plans=plans,
                                                         source_event_id=self._prompt(db, "interrupted").split(":", 1)[1])
            for plan in plans:
                plan.path.write_bytes(plan.after)
            before = [plan.path.read_bytes() for plan in plans]
            service.list(target="global_agents")
            with self.assertRaises(CoreError):
                service.deploy(proposal=proposal, approval_ref="invalid")
            self.assertEqual(before, [plan.path.read_bytes() for plan in plans])
            self.assertTrue(journal.is_dir())
            result = service.deploy(proposal=proposal, approval_ref=self._prompt(db, "recover and deploy"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(source_file.read_bytes(), target.read_bytes())
            self.assertFalse(journal.exists())
            self.assertEqual(1, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_partial_committed_cleanup_remains_retryable(self) -> None:
        with self._database() as db:
            service = self._service(db)

            def partial_cleanup(directory, *args, **kwargs):
                (Path(directory) / "0.before").unlink()
                raise PermissionError("cleanup stopped after its first file")

            with patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=partial_cleanup):
                with self.assertRaises(CoreError) as caught:
                    service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertEqual("instruction_cleanup_required", caught.exception.code)
            after = (self.project / "AGENTS.md").read_bytes()
            self.assertEqual(1, service.list()["state_counts"]["生效中"])
            result = service.deploy(proposal=_proposal(action="A second behavior."),
                                    approval_ref=self._prompt(db, "add a second behavior"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(2, service.list()["state_counts"]["生效中"])
            self.assertEqual(2, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])
            self.assertNotEqual(after, (self.project / "AGENTS.md").read_bytes())
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_recovery_waits_before_checking_snapshots_removed_by_another_executor(self) -> None:
        with self._database() as db:
            service = self._service(db)
            plans = service._deploy_plans(proposal=_proposal(), supersedes=())
            journal = service.coordinator._write_journal(transaction_id="tx_concurrent_cleanup", plans=plans,
                source_event_id=self._prompt(db, "interrupted").split(":", 1)[1])
            validate = service.coordinator._validate_journal_files

            def retire_before_validation(**kwargs):
                journal.rename(journal.with_name(f".cleanup-{journal.name}"))
                return validate(**kwargs)

            with patch.object(service.coordinator, "_validate_journal_files", side_effect=retire_before_validation):
                service.coordinator.recover()
            self.assertFalse((self.project / "AGENTS.md").exists())
            service.coordinator.recover()
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_partial_cleanup_after_rollback_preserves_before_state(self) -> None:
        with self._database() as db:
            service = self._service(db)

            def partial_cleanup(directory, *args, **kwargs):
                (Path(directory) / "0.before").unlink()
                raise PermissionError("cleanup stopped")

            with patch.object(service.authorization, "consume", side_effect=RuntimeError("commit rejected")):
                with patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=partial_cleanup):
                    with self.assertRaisesRegex(RuntimeError, "commit rejected"):
                        service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertFalse((self.project / "AGENTS.md").exists())
            self.assertEqual(0, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])
            result = service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "retry"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(1, service.list()["state_counts"]["生效中"])
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_cleanup_completed_by_another_executor_reports_success(self) -> None:
        with self._database() as db:
            service = self._service(db)
            remove = shutil.rmtree

            def concurrent_cleanup(directory, *args, **kwargs):
                remove(directory, *args, **kwargs)
                raise FileNotFoundError("another executor already completed cleanup")

            with patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=concurrent_cleanup):
                result = service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(1, service.list()["state_counts"]["生效中"])
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_recovery_rejects_an_aliased_journal_root_without_deleting_external_data(self) -> None:
        external = self.root / "outside-journal-owner"
        garbage = external / (".cleanup-tx_" + "a" * 32)
        garbage.mkdir(parents=True)
        sentinel = garbage / "user-data.txt"
        sentinel.write_bytes(b"outside the journal owner")
        with self._database() as db:
            service = self._service(db)
            alias = service.coordinator.journal_root
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(alias), str(external)],
                               check=True, capture_output=True)
            else:
                alias.symlink_to(external, target_is_directory=True)
            with self.assertRaises(CoreError) as caught:
                service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertEqual("instruction_target_unsafe", caught.exception.code)
            self.assertEqual(b"outside the journal owner", sentinel.read_bytes())
            self.assertFalse((self.project / "AGENTS.md").exists())
            self.assertEqual(0, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_cleanup_removed_before_physical_recheck_is_complete(self) -> None:
        with self._database() as db:
            service = self._service(db)
            rename = Path.rename

            def cleanup_after_rename(path, target):
                result = rename(path, target)
                if Path(target).name.startswith(".cleanup-tx_"):
                    shutil.rmtree(target)
                return result

            with patch.object(Path, "rename", new=cleanup_after_rename):
                result = service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(1, service.list()["state_counts"]["生效中"])
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_cleanup_tolerates_a_concurrently_removed_child_on_older_python(self) -> None:
        with self._database() as db:
            service = self._service(db)
            remove = shutil.rmtree

            def older_python_cleanup(directory, *args, **kwargs):
                child = Path(directory) / "0.before"
                child.unlink()
                error = FileNotFoundError("another executor removed this child")
                handler = kwargs.get("onerror")
                if handler is None:
                    raise error
                handler(os.unlink, str(child), (FileNotFoundError, error, None))
                remove(directory, *args, **kwargs)

            with patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=older_python_cleanup):
                result = service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            self.assertEqual("deployed", result.action)
            self.assertEqual(1, service.list()["state_counts"]["生效中"])
            self.assertFalse(service.coordinator.journal_root.exists())

    def test_committed_cleanup_recovery_survives_runtime_event_retention(self) -> None:
        self._assert_recovery_after_event_retention(committed_marker=True)

    def test_recovery_preserves_unknown_commit_after_event_retention(self) -> None:
        self._assert_recovery_after_event_retention(committed_marker=False)

    def test_legacy_committed_journal_survives_runtime_retention(self) -> None:
        self._assert_recovery_after_event_retention(committed_marker=True, legacy=True)

    def test_legacy_unproven_journal_preserves_targets(self) -> None:
        self._assert_recovery_after_event_retention(committed_marker=False, legacy=True)

    def _assert_recovery_after_event_retention(self, *, committed_marker: bool, legacy: bool = False) -> None:
        with self._database() as db:
            service = self._service(db)
            set_state = service.coordinator._set_journal_state

            def fail_committed_marker(directory: Path, state: str) -> None:
                if state == "committed":
                    raise PermissionError("busy")
                set_state(directory, state)

            fault = (patch("agent_memory_sidecar.rule_service.shutil.rmtree", side_effect=PermissionError("busy"))
                     if committed_marker else patch.object(service.coordinator, "_set_journal_state", side_effect=fail_committed_marker))
            with fault, self.assertRaises(CoreError):
                service.deploy(proposal=_proposal(), approval_ref=self._prompt(db, "remember"))
            if legacy:
                manifest_path = next(service.coordinator.journal_root.glob("*/manifest.json"))
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["contract_version"] = "instruction_transaction_v1"
                del manifest["source_event_id"]
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            target = self.project / "AGENTS.md"
            after = target.read_bytes()
            RuntimeLedger(db).capture_prompt(identity=self.identity, source_session="later", prompt="a later task", metadata={},
                                            now=(datetime.now(UTC) + timedelta(days=8)).isoformat())
            self.assertEqual(0, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])
            if committed_marker:
                service.coordinator.recover()
                self.assertFalse(service.coordinator.journal_root.exists())
            else:
                with self.assertRaises(CoreError) as raised:
                    service.coordinator.recover()
                self.assertEqual("instruction_recovery_unproven", raised.exception.code)
                self.assertTrue(service.coordinator.journal_root.exists())
            self.assertEqual(after, target.read_bytes())

    def test_recovery_rechecks_commit_after_acquiring_file_locks(self) -> None:
        with self._database() as db:
            service = self._service(db)
            ref = self._prompt(db, "remember")
            approval = service.authorization.validate(approval_ref=ref, identity=self.identity)
            plans = service._deploy_plans(proposal=_proposal(), supersedes=())
            transaction_id = "tx_concurrent_commit"
            journal = service.coordinator._write_journal(transaction_id=transaction_id, plans=plans,
                                                         source_event_id=approval.event.event_id)
            plans[0].path.write_bytes(plans[0].after)
            lock_paths = service.repository.lock_paths

            @contextmanager
            def commit_before_lock_is_acquired(paths):
                with lock_paths(paths):
                    with db.transaction():
                        service.authorization.consume(approval=approval, operation="rule.deploy", request_sha256=None,
                                                      result_rule_id=plans[0].rule.rule_id, transaction_id=transaction_id)
                    service.coordinator._set_journal_state(journal, "committed")
                    yield

            with patch.object(service.repository, "lock_paths", commit_before_lock_is_acquired):
                service.coordinator.recover()
            self.assertEqual(plans[0].after, plans[0].path.read_bytes())
            self.assertEqual(1, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_consumption_rejects_a_prompt_replaced_after_validation(self) -> None:
        with self._database() as db:
            service = self._service(db)
            ref = self._prompt(db, "remember")
            prepare = service._deploy_plans

            def replace_prompt_then_plan(**kwargs):
                self._prompt(db, "a later request")
                return prepare(**kwargs)

            with patch.object(service, "_deploy_plans", side_effect=replace_prompt_then_plan):
                with self.assertRaises(CoreError) as raised:
                    service.deploy(proposal=_proposal(), approval_ref=ref)
            self.assertEqual("approval_invalid", raised.exception.code)
            self.assertFalse((self.project / "AGENTS.md").exists())
            self.assertEqual(0, db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0])

    def test_recovery_empty_root_cleanup_is_idempotent(self) -> None:
        with self._database() as db:
            service = self._service(db)
            rmdir = Path.rmdir

            def removed_by_other_executor(path):
                rmdir(path)
                raise FileNotFoundError("another executor already removed the empty root")

            for method in ("iterdir", "rmdir"):
                with self.subTest(method=method):
                    service.coordinator.journal_root.mkdir()
                    with patch.object(Path, method, removed_by_other_executor):
                        self.assertEqual([], service.coordinator.recover())
                    self.assertFalse(service.coordinator.journal_root.exists())

    def test_approval_is_current_scope_bound_and_single_use(self) -> None:
        with self._database() as db:
            service = self._service(db)
            approval = self._prompt(db, "remember")
            service.deploy(
                proposal=_proposal(),
                approval_ref=approval,
            )
            with self.assertRaises(CoreError) as reused:
                service.deploy(
                    proposal=_proposal(),
                    approval_ref=approval,
                )
            self.assertEqual(reused.exception.code, "approval_invalid")
            other = ProjectIdentity(
                cwd=str(self.root / "secondary"),
                repo_root=str(self.root / "secondary"),
                branch="main",
                scope_key=str((self.root / "secondary").resolve()),
            )
            with self.assertRaises(CoreError) as mismatch:
                RuleService(
                    db=db,
                    identity=other,
                    repository=self._repository(),
                ).deploy(
                    proposal=_proposal(action="Another action."),
                    approval_ref=self._prompt(db, "new"),
                )
            self.assertEqual(mismatch.exception.code, "scope_mismatch")

    def test_project_target_is_primary_scope_even_without_git(self) -> None:
        primary = self.root / "plain-primary"
        secondary = self.root / "secondary-resource"
        primary.mkdir()
        secondary.mkdir()
        identity = ProjectIdentity(
            cwd=str(secondary),
            repo_root=None,
            branch=None,
            scope_key=str(primary.resolve()),
        )
        with self._database() as db:
            event = RuntimeLedger(db).capture_prompt(
                identity=identity,
                source_session="plain-folder",
                prompt="remember in primary",
                metadata={},
            )
            result = RuleService(
                db=db,
                identity=identity,
                repository=self._repository(),
            ).deploy(
                proposal=_proposal(),
                approval_ref=f"user_prompt:{event.event_id}",
            )
        self.assertTrue(
            result.plans[0].path.samefile(primary / "AGENTS.md")
        )
        self.assertTrue((primary / "AGENTS.md").is_file())
        self.assertFalse((secondary / "AGENTS.md").exists())



    def test_global_preflight_uses_host_override_context_after_parity(self) -> None:
        source_root = self.root / "global-source"
        source_file = source_root / "global/AGENTS.md"
        source_file.parent.mkdir(parents=True)
        source_file.write_bytes(b"# Global\n")
        (source_file.parent / "AGENTS.override.md").write_bytes(b"# Source checkout only\n")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source_file.read_bytes())
        digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
        proposed = _proposal(scope="global", target="global_agents")
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(source_root=source_root, source_commit="a" * 40,
                    source_file_sha256=digest, target_file_sha256=digest)
            service = self._service(db)
            observed = service.repository.read_target(target="global_agents", identity=self.identity)
            self.assertFalse(observed.shadowed)
            preview = preview_rule(proposal=proposed, target_file=observed.path)
            self.assertEqual(preview["status"], "ready")
            self.assertEqual(target.read_bytes(), source_file.read_bytes())
            approval = self._prompt(db, "Remember this exact global behavior.")
            (self.codex / "AGENTS.override.md").write_bytes(b"# Effective host override\n")
            blocked = preview_rule(proposal=proposed, target_file=observed.path)
            self.assertEqual(blocked["error_code"], "instruction_target_shadowed")
            with self.assertRaises(CoreError) as raised:
                service.deploy(proposal=proposed, approval_ref=approval)
            self.assertEqual(raised.exception.code, blocked["error_code"])
            self.assertEqual(db.conn.execute("SELECT count(*) FROM approval_consumptions").fetchone()[0], 0)
            (self.codex / "AGENTS.override.md").unlink()
            result = service.deploy(proposal=proposed, approval_ref=approval)
            self.assertEqual(result.action, "deployed")
            self.assertEqual(target.read_bytes(), source_file.read_bytes())
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), preview["target_after_sha256"])
        # The generated consumer instructions must select the same host context proved above.
        skill = build_skill_files()["SKILL.md"]
        self.assertIn("effective host `AGENTS.md` target", skill)
        self.assertNotIn("preview the canonical Owner", skill)

    def test_global_deploy_updates_source_and_target_or_restores_both(self) -> None:
        source_root = self.root / "global-source"
        source_file = source_root / "global" / "AGENTS.md"
        source_file.parent.mkdir(parents=True)
        source_file.write_text("# Global\n", encoding="utf-8", newline="\n")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source_file.read_bytes())
        digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(
                    source_root=source_root,
                    source_commit="a" * 40,
                    source_file_sha256=digest,
                    target_file_sha256=digest,
                )
            service = self._service(db)
            proposal = _proposal(
                scope="global",
                target="global_agents",
            )
            approval = self._prompt(db, "remember globally")
            result = service.deploy(
                proposal=proposal,
                approval_ref=approval,
            )
            self.assertTrue(result.publication_required)
            self.assertEqual(source_file.read_bytes(), target.read_bytes())

            before = source_file.read_bytes()
            approval2 = self._prompt(db, "edit globally")
            calls = 0

            def fail_second(path: Path, data: bytes) -> None:
                nonlocal calls
                from agent_memory_sidecar.instructions import atomic_write

                calls += 1
                if calls == 2:
                    raise CoreError("injected_failure", "second write failed")
                atomic_write(path, data)

            with patch(
                "agent_memory_sidecar.rule_service.atomic_write",
                side_effect=fail_second,
            ):
                with self.assertRaises(CoreError):
                    service.deploy(
                        proposal=_proposal(
                            scope="global",
                            target="global_agents",
                            action="Use the edited global rule.",
                        ),
                        approval_ref=approval2,
                        supersedes=result.rule.rule_id,
                    )
            self.assertEqual(source_file.read_bytes(), before)
            self.assertEqual(target.read_bytes(), before)

    def test_multiple_rules_are_consolidated_atomically_in_stable_order(self) -> None:
        original = b"# User-owned guidance\n\n"
        target = self.project / "AGENTS.md"
        target.write_bytes(original)
        with self._database() as db:
            service = self._service(db)
            first = service.deploy(
                proposal=_proposal(action="First behavior."),
                approval_ref=self._prompt(db, "first"),
            ).rule
            second = service.deploy(
                proposal=_proposal(action="Second behavior."),
                approval_ref=self._prompt(db, "second"),
            ).rule
            third = service.deploy(
                proposal=_proposal(action="Third behavior."),
                approval_ref=self._prompt(db, "third"),
            ).rule
            merged_proposal = _proposal(action="Merged first and second behavior.")
            merged = service.deploy(
                proposal=merged_proposal,
                approval_ref=self._prompt(db, "merge"),
                supersedes=[second.rule_id, first.rule_id],
            )
            self.assertEqual(merged.action, "consolidated")
            rules = service.repository.read_target(
                target="project_agents",
                identity=self.identity,
            ).rules
            self.assertEqual(
                [rule.rule_id for rule in rules],
                [merged.rule.rule_id, third.rule_id],
            )
            self.assertIn(original, target.read_bytes())
            request_hash = str(
                db.conn.execute(
                    """
                    SELECT request_sha256 FROM approval_consumptions
                    WHERE result_rule_id = ?
                    """,
                    (merged.rule.rule_id,),
                ).fetchone()[0]
            )
            self.assertEqual(len(request_hash), 64)
            self.assertNotEqual(request_hash, merged_proposal.proposal_sha256)








    def test_instruction_target_rejects_symbolic_and_hard_links(self) -> None:
        outside = self.root / "outside-agents.md"
        outside.write_text("# Outside\n", encoding="utf-8")
        target = self.project / "AGENTS.md"
        try:
            target.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable: {exc}")
        with self._database() as db:
            service = self._service(db)
            with self.assertRaises(CoreError) as raised:
                service.list(target="project_agents")
            self.assertEqual(raised.exception.code, "instruction_target_unsafe")
        target.unlink()
        target.write_text("# Project\n", encoding="utf-8")
        alias = self.root / "hardlink-agents.md"
        try:
            alias.hardlink_to(target)
        except OSError as exc:
            self.skipTest(f"hard links unavailable: {exc}")
        with self._database() as db:
            service = self._service(db)
            with self.assertRaises(CoreError) as raised:
                service.list(target="project_agents")
            self.assertEqual(raised.exception.code, "instruction_target_unsafe")

    def test_instruction_target_rejects_ancestor_directory_alias(self) -> None:
        physical = self.root / "physical-project"
        inner = physical / "existing"
        inner.mkdir(parents=True)
        (inner / "AGENTS.md").write_text("# Outside\n", encoding="utf-8")
        alias = self.root / "project-alias"
        try:
            alias.symlink_to(physical, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"directory symbolic links unavailable: {exc}")
        original = self.identity
        logical_project = alias / "existing"
        self.identity = ProjectIdentity(
            cwd=str(logical_project),
            repo_root=str(logical_project),
            branch="main",
            scope_key=str(logical_project),
        )
        try:
            with self._database() as db:
                service = self._service(db)
                with self.assertRaises(CoreError) as raised:
                    service.list(target="project_agents")
                self.assertEqual(raised.exception.code, "instruction_target_unsafe")
        finally:
            self.identity = original

    def test_global_instruction_source_root_rejects_symbolic_alias(self) -> None:
        physical = self.root / "physical-source"
        source = physical / "global" / "AGENTS.md"
        source.parent.mkdir(parents=True)
        source.write_text("# Global\n", encoding="utf-8")
        alias = self.root / "source-alias"
        try:
            alias.symlink_to(physical, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"directory symbolic links unavailable: {exc}")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source.read_bytes())
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(
                    source_root=alias,
                    source_commit="a" * 40,
                    source_file_sha256=digest,
                    target_file_sha256=digest,
                )
            service = self._service(db)
            proposal = _proposal(
                action="Do not follow a global source alias.",
                scope="global",
                target="global_agents",
            )
            with self.assertRaises(CoreError) as raised:
                service.deploy(
                    proposal=proposal,
                    approval_ref=self._prompt(db, "remember global"),
                )
            self.assertEqual(raised.exception.code, "instruction_target_unsafe")










    def test_global_consolidation_updates_both_complete_documents(self) -> None:
        source_root = self.root / "global-source"
        source_file = source_root / "global" / "AGENTS.md"
        source_file.parent.mkdir(parents=True)
        source_file.write_text("# Global\n", encoding="utf-8", newline="\n")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source_file.read_bytes())
        digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(
                    source_root=source_root,
                    source_commit="a" * 40,
                    source_file_sha256=digest,
                    target_file_sha256=digest,
                )
            service = self._service(db)
            first = service.deploy(
                proposal=_proposal(
                    action="First global behavior.",
                    scope="global",
                    target="global_agents",
                ),
                approval_ref=self._prompt(db, "first global"),
            ).rule
            second = service.deploy(
                proposal=_proposal(
                    action="Second global behavior.",
                    scope="global",
                    target="global_agents",
                ),
                approval_ref=self._prompt(db, "second global"),
            ).rule
            merged = service.deploy(
                proposal=_proposal(
                    action="Merged global behavior.",
                    scope="global",
                    target="global_agents",
                ),
                approval_ref=self._prompt(db, "merge global"),
                supersedes=[second.rule_id, first.rule_id],
            )
            self.assertEqual(merged.action, "consolidated")
            self.assertTrue(merged.publication_required)
            self.assertEqual(source_file.read_bytes(), target.read_bytes())
            parsed = service.repository.read_target(
                target="global_agents",
                identity=self.identity,
            )
            self.assertEqual(
                [rule.rule_id for rule in parsed.rules],
                [merged.rule.rule_id],
            )

    def test_invalid_superseded_sets_do_not_consume_approval(self) -> None:
        with self._database() as db:
            service = self._service(db)
            existing = service.deploy(
                proposal=_proposal(action="Existing behavior."),
                approval_ref=self._prompt(db, "existing"),
            ).rule
            approval = self._prompt(db, "invalid duplicate merge")
            with self.assertRaises(CoreError) as duplicate:
                service.deploy(
                    proposal=_proposal(action="Replacement."),
                    approval_ref=approval,
                    supersedes=[existing.rule_id, existing.rule_id],
                )
            self.assertEqual(duplicate.exception.code, "rule_revision_invalid")
            self.assertEqual(
                db.conn.execute(
                    """
                    SELECT COUNT(*) FROM approval_consumptions
                    WHERE approval_ref_sha256 = ?
                    """,
                    (
                        hashlib.sha256(approval.encode("utf-8")).hexdigest(),
                    ),
                ).fetchone()[0],
                0,
            )
            with self.assertRaises(CoreError) as missing:
                service.deploy(
                    proposal=_proposal(action="Replacement."),
                    approval_ref=approval,
                    supersedes=["rule_000000000000"],
                )
            self.assertEqual(missing.exception.code, "rule_revision_invalid")




    def test_override_blocks_effective_state(self) -> None:
        (self.project / "AGENTS.override.md").write_text(
            "override",
            encoding="utf-8",
        )
        with self._database() as db:
            approval = self._prompt(db, "remember")
            with self.assertRaises(CoreError) as raised:
                self._service(db).deploy(
                    proposal=_proposal(),
                    approval_ref=approval,
                )
            self.assertEqual(
                raised.exception.code,
                "instruction_target_shadowed",
            )

    def test_managed_block_has_deterministic_eight_kib_limit(self) -> None:
        repository = self._repository()
        snapshot = DocumentSnapshot(
            target="project_agents",
            path=self.project / "AGENTS.md",
            existed=False,
            data=b"",
            rules=(),
            outside=b"",
            shadowed=False,
        )
        rules = tuple(
            ConfirmedRule.from_proposal(
                _proposal(
                    action=f"{index} " + ("x" * 850),
                )
            )
            for index in range(10)
        )
        with self.assertRaises(CoreError) as raised:
            plan_replace(
                snapshot=snapshot,
                rules=rules,
                rule=rules[-1],
                action="deployed",
            )
        self.assertEqual(
            raised.exception.code,
            "instruction_capacity_exceeded",
        )
        self.assertEqual(raised.exception.details["before_bytes"], 0)
        self.assertGreater(
            raised.exception.details["projected_bytes"],
            raised.exception.details["budget_bytes"],
        )
        self.assertEqual(MAX_MANAGED_BLOCK_BYTES, 8192)
        self.assertIsNotNone(repository)

    def test_capacity_failure_does_not_consume_approval(self) -> None:
        rules: list[ConfirmedRule] = []
        index = 0
        while True:
            candidate = ConfirmedRule.from_proposal(
                _proposal(action=f"{index} " + ("x" * 850))
            )
            projected = (*rules, candidate)
            if len(managed_block_bytes(projected, newline="\n")) > 8192:
                break
            rules.append(candidate)
            index += 1
        target = self.project / "AGENTS.md"
        target.write_bytes(managed_block_bytes(tuple(rules), newline="\n"))
        with self._database() as db:
            service = self._service(db)
            approval = self._prompt(db, "overflow")
            with self.assertRaises(CoreError) as raised:
                service.deploy(
                    proposal=_proposal(action="y" * 850),
                    approval_ref=approval,
                )
            self.assertEqual(
                raised.exception.code,
                "instruction_capacity_exceeded",
            )
            self.assertEqual(
                raised.exception.details["before_bytes"],
                len(managed_block_bytes(tuple(rules), newline="\n")),
            )
            self.assertEqual(
                db.conn.execute(
                    "SELECT COUNT(*) FROM approval_consumptions"
                ).fetchone()[0],
                0,
            )

    def test_rendered_rule_has_exact_one_kib_limit(self) -> None:
        one_character = ConfirmedRule.from_proposal(
            _proposal(action="x")
        )
        fixed_bytes = len(
            render_rule(one_character, newline="\n").encode("utf-8")
        ) - 1
        maximum_action_bytes = MAX_RENDERED_RULE_BYTES - fixed_bytes
        boundary = ConfirmedRule.from_proposal(
            _proposal(action="x" * maximum_action_bytes)
        )
        self.assertEqual(
            len(render_rule(boundary, newline="\n").encode("utf-8")),
            MAX_RENDERED_RULE_BYTES,
        )
        with self.assertRaises(CoreError) as raised:
            ConfirmedRule.from_proposal(
                _proposal(action="x" * (maximum_action_bytes + 1))
            )
        self.assertEqual(
            raised.exception.code,
            "instruction_capacity_exceeded",
        )

    def test_recovery_refuses_to_overwrite_unrelated_post_crash_edits(self) -> None:
        with self._database() as db:
            service = self._service(db)
            plans = service._deploy_plans(  # noqa: SLF001
                proposal=_proposal(),
                supersedes=None,
            )
            service.coordinator._write_journal(  # noqa: SLF001
                transaction_id="tx_" + ("a" * 32),
                plans=plans,
                source_event_id=self._prompt(db, "interrupted").split(":", 1)[1],
            )
            target = self.project / "AGENTS.md"
            target.write_text("user edit after crash\n", encoding="utf-8")
            with self.assertRaises(CoreError) as raised:
                service.coordinator.recover()
            self.assertEqual(
                raised.exception.code,
                "instruction_recovery_drift",
            )
            self.assertEqual(
                target.read_text(encoding="utf-8"),
                "user edit after crash\n",
            )

    def _database(self) -> CoreDatabase:
        return CoreDatabase(
            self.store,
            create=not self.store.exists(),
            now=(
                "2026-07-24T00:00:00+00:00"
                if not self.store.exists()
                else None
            ),
        )

    def _repository(self) -> InstructionRepository:
        return InstructionRepository(
            codex_home=self.codex,
            lock_root=self.root / "locks",
        )

    def _service(self, db: CoreDatabase) -> RuleService:
        return RuleService(
            db=db,
            identity=self.identity,
            repository=self._repository(),
        )

    def test_pre_commit_rollback_preserves_concurrent_external_edit(self) -> None:
        source_root = self.root / "global-source"
        source_file = source_root / "global" / "AGENTS.md"
        source_file.parent.mkdir(parents=True)
        source_file.write_bytes(b"# Global\n")
        target = self.codex / "AGENTS.md"
        target.write_bytes(source_file.read_bytes())
        digest = hashlib.sha256(source_file.read_bytes()).hexdigest()
        with self._database() as db:
            with db.transaction():
                InstallationRegistry(db).bind_global(
                    source_root=source_root,
                    source_commit="a" * 40,
                    source_file_sha256=digest,
                    target_file_sha256=digest,
                )
            service = self._service(db)
            approval = self._prompt(db, "Remember global rule")
            real_write = service.coordinator._atomic_write
            calls = {"n": 0}

            def write_then_concurrent_edit(path: Path, data: bytes) -> None:
                calls["n"] += 1
                if calls["n"] == 1:
                    real_write(path, data)
                    return
                # Simulate a concurrent user edit to the first file just as the second write fails.
                source_file.write_bytes(b"# Concurrent user edit\n")
                raise OSError("simulated second write failure")

            with patch.object(service.coordinator, "_atomic_write", side_effect=write_then_concurrent_edit):
                with self.assertRaises(OSError):
                    service.deploy(proposal=_proposal(scope="global", target="global_agents"), approval_ref=approval)
            # Concurrent edit must NOT be clobbered, untouched second target remains original, and journal is preserved.
            self.assertEqual(b"# Concurrent user edit\n", source_file.read_bytes())
            self.assertEqual(b"# Global\n", target.read_bytes())
            self.assertTrue(service.coordinator.journal_root.exists())

    def _prompt(self, db: CoreDatabase, prompt: str) -> str:
        event = RuntimeLedger(db).capture_prompt(
            identity=self.identity,
            source_session="session",
            prompt=prompt,
            metadata={},
        )
        return f"user_prompt:{event.event_id}"


def _proposal(
    *,
    action: str = "Run the relevant tests before reporting completion.",
    scope: str = "project",
    target: str = "project_agents",
) -> RuleProposal:
    return RuleProposal.from_payload(
        {
            "trigger": "When reviewing repository changes.",
            "action": action,
            "skip_boundary": "Skip for prose-only work.",
            "scope": scope,
            "why": "Avoid repeat regressions.",
            "evidence": "The user explicitly required verified completion.",
            "instruction_target": target,
        }
    )

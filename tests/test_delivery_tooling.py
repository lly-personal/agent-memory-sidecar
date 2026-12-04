from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SyncReleaseVersionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sync = _load("test_sync_release_versions_mod", "scripts/sync_release_versions.py")
        cls.builder = _load("test_builder_for_sync_mod", "scripts/build_release_artifacts.py")

    def _copy_sync_surface(self, dst: Path) -> None:
        files = (
            "pyproject.toml",
            "src/agent_memory_sidecar/__init__.py",
            "plugins/agent-memory-sidecar/.codex-plugin/plugin.json",
            "plugins/agent-memory-sidecar/.claude-plugin/plugin.json",
            ".claude-plugin/marketplace.json",
            ".agents/plugins/marketplace.json",
            "COMPATIBILITY.md",
            "README.md",
        )
        for rel in files:
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, target)

    def test_repo_check_passes_cleanly(self) -> None:
        result = self.sync.sync_versions(ROOT, apply=False)
        self.assertEqual("ok", result["status"], result)
        self.assertEqual([], result["changed_or_drifted"])

    def test_apply_synchronizes_all_core_and_plugin_versions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "repo"
            self._copy_sync_surface(fake)
            applied = self.sync.sync_versions(
                fake,
                core="2.1.0",
                plugin="2.1.0",
                apply=True,
            )
            self.assertEqual("ok", applied["status"])
            rechecked = self.sync.sync_versions(fake, apply=False)
            self.assertEqual("ok", rechecked["status"], rechecked)
            self.assertEqual(
                {"core": "2.1.0", "plugin": "2.1.0"},
                self.builder.version_facts(fake),
            )


class VerifyReleaseSandboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.gate = _load("test_verify_release_sandbox_mod", "scripts/verify_release_sandbox.py")

    def _make_fake_runner(
        self,
        *,
        exit_code: int = 0,
        envelope: dict | None = None,
        prose_only: bool = False,
        spoof_command: bool = False,
        mutate_agents: Path | None = None,
        captured_env: list[dict[str, str] | None] | None = None,
    ):
        commit = "a" * 40
        entry_holder: dict[str, Path] = {}

        def fake_run(
            command: list[str],
            *,
            cwd: Path | None = None,
            input_text: str | None = None,
            env: dict[str, str] | None = None,
            timeout: int = 120,
        ):
            del cwd, timeout
            if command[:3] == ["git", "-C", str(self.fake_root)] and "status" in command:
                return subprocess.CompletedProcess(command, 0, "", "")
            if command[:3] == ["git", "-C", str(self.fake_root)] and "rev-parse" in command:
                return subprocess.CompletedProcess(command, 0, commit + "\n", "")
            if command[:3] == ["git", "-C", str(self.fake_root)] and "archive" in command:
                out = Path(command[command.index("-o") + 1])
                out.write_bytes(b"tar")
                return subprocess.CompletedProcess(command, 0, "", "")
            if command[0] == "tar":
                return subprocess.CompletedProcess(command, 0, "", "")
            if "-m" in command and "build" in command:
                outdir = Path(command[command.index("--outdir") + 1])
                (outdir / "agent_memory_sidecar-0.7.5-py3-none-any.whl").write_bytes(b"fake-wheel")
                return subprocess.CompletedProcess(command, 0, "", "")
            if "-m" in command and "pip" in command:
                return subprocess.CompletedProcess(command, 0, "", "")
            if command[0] == "icacls":
                return subprocess.CompletedProcess(command, 0, "", "")
            if "-c" in command and "install_skill" in command[command.index("-c") + 1]:
                skill_root = Path(command[-1])
                entry = skill_root / "agent-memory" / "scripts" / "agent-memory.py"
                entry.parent.mkdir(parents=True, exist_ok=True)
                entry.write_text("# entry\n", encoding="utf-8")
                entry_holder["entry"] = entry
                return subprocess.CompletedProcess(command, 0, "", "")
            if command[0] == "fake-codex":
                assert "--json" in command and input_text and "rule list" in input_text
                if captured_env is not None:
                    captured_env.append(env)
                if mutate_agents is not None:
                    mutate_agents.write_text("tampered\n", encoding="utf-8")
                if prose_only:
                    fake_msg = json.dumps({
                        "type": "item.completed",
                        "item": {"id": "item_1", "type": "agent_message", "text": json.dumps({"candidate_rc": 0, "status": "ok", "rules_count": 3})},
                    })
                    return subprocess.CompletedProcess(command, 0, fake_msg + "\n", "")
                if envelope is None:
                    return subprocess.CompletedProcess(command, 1, "", "sandbox crash")
                cmd_text = str(entry_holder["entry"]).replace("\\", "\\\\")
                executed_cmd = (
                    f'"pwsh.exe" -Command "echo \\"{cmd_text} rule list\\""'
                    if spoof_command
                    else f'"pwsh.exe" -Command "python -B -S \\"{cmd_text}\\" rule list"'
                )
                cmd_event = json.dumps({
                    "type": "item.completed",
                    "item": {
                        "id": "item_2",
                        "type": "command_execution",
                        "command": executed_cmd,
                        "aggregated_output": json.dumps(envelope),
                        "exit_code": exit_code,
                        "status": "completed",
                    },
                })
                return subprocess.CompletedProcess(command, 0, cmd_event + "\n", "")
            raise AssertionError(f"unexpected command: {command}")

        return fake_run

    def test_sandbox_gate_passes_and_rejects_prose_spoofing_mutation_or_failure(self) -> None:
        valid_envelope = {
            "contract_version": "agent_memory_result_v1",
            "operation": "rule.list",
            "status": "ok",
            "data": {
                "rules": [{"id": "r1"}, {"id": "r2"}, {"id": "r3"}],
                "pending_count": None,
                "pending_status": "store_access_restricted",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fake_root = base / "repo"
            self.fake_root.mkdir()
            (self.fake_root / "AGENTS.md").write_text("# proj\n", encoding="utf-8")
            codex_home = base / "codex_home"
            codex_home.mkdir()
            (codex_home / "AGENTS.md").write_text("# global\n", encoding="utf-8")

            captured_env: list[dict[str, str] | None] = []
            ok_receipt = self.gate.verify_candidate_in_codex_sandbox(
                root=self.fake_root,
                codex_home=codex_home,
                runner=self._make_fake_runner(envelope=valid_envelope, captured_env=captured_env),
                codex_executable="fake-codex",
            )
            self.assertEqual("passed", ok_receipt["status"])
            self.assertEqual("a" * 40, ok_receipt["commit"])
            self.assertEqual(3, ok_receipt["observed"]["rules_count"])
            self.assertEqual("codex_exec_json_command_execution", ok_receipt["observed"]["verified_via"])
            self.assertTrue(ok_receipt["protected_targets_unchanged"])
            self.assertEqual(str(codex_home), captured_env[0]["CODEX_HOME"])

            with self.assertRaisesRegex(self.gate.SandboxGateError, "sandbox_gate_command_not_executed"):
                self.gate.verify_candidate_in_codex_sandbox(
                    root=self.fake_root,
                    codex_home=codex_home,
                    runner=self._make_fake_runner(prose_only=True),
                    codex_executable="fake-codex",
                )

            with self.assertRaisesRegex(self.gate.SandboxGateError, "sandbox_gate_command_not_executed"):
                self.gate.verify_candidate_in_codex_sandbox(
                    root=self.fake_root,
                    codex_home=codex_home,
                    runner=self._make_fake_runner(envelope=valid_envelope, spoof_command=True),
                    codex_executable="fake-codex",
                )

            with self.assertRaisesRegex(self.gate.SandboxGateError, "sandbox_gate_candidate_nonzero_exit"):
                self.gate.verify_candidate_in_codex_sandbox(
                    root=self.fake_root,
                    codex_home=codex_home,
                    runner=self._make_fake_runner(exit_code=1, envelope={"status": "error"}),
                    codex_executable="fake-codex",
                )

            with self.assertRaisesRegex(self.gate.SandboxGateError, "sandbox_gate_global_agents_mutated"):
                self.gate.verify_candidate_in_codex_sandbox(
                    root=self.fake_root,
                    codex_home=codex_home,
                    runner=self._make_fake_runner(envelope=valid_envelope, mutate_agents=codex_home / "AGENTS.md"),
                    codex_executable="fake-codex",
                )


class PublishReleaseEnhancementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.promotion = _load("test_publish_release_enh_mod", "scripts/publish_release.py")
        cls.promo_tests = _load("test_release_promo_helpers", "tests/test_release_promotion.py")

    def test_download_draft_verifies_draft_flag_digests_and_path_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture_dir = self.promo_tests.make_fixture(root)
            out_dir = root / "downloaded"

            def make_runner(*, is_draft: bool = True, tamper_sums: str | None = None):
                def fake_download(command: list[str], cwd: Path) -> str:
                    del cwd
                    if command[:3] == ["gh", "release", "view"]:
                        return json.dumps({
                            "assets": [],
                            "isDraft": is_draft,
                            "isImmutable": not is_draft,
                            "isPrerelease": False,
                            "name": self.promo_tests.TAG,
                            "publishedAt": "" if is_draft else "2026-11-24T00:00:00Z",
                            "tagName": self.promo_tests.TAG,
                            "url": "https://example.invalid/r",
                        })
                    assert command[:3] == ["gh", "release", "download"]
                    dst = Path(command[command.index("--dir") + 1])
                    for f in fixture_dir.rglob("*"):
                        if f.is_file():
                            shutil.copyfile(f, dst / f.name)
                    if tamper_sums is not None:
                        (dst / "SHA256SUMS").write_text(tamper_sums, encoding="utf-8")
                    return ""

                return fake_download

            result = self.promotion.download_draft_assets(
                root=root,
                repository=self.promo_tests.REPOSITORY,
                tag=self.promo_tests.TAG,
                output_dir=out_dir,
                runner=make_runner(is_draft=True),
            )
            self.assertEqual("draft_assets_downloaded", result["status"])
            self.assertTrue((out_dir / "core/agent_memory_sidecar-0.3.7-py3-none-any.whl").is_file())

            with self.assertRaisesRegex(self.promotion.PromotionError, "promotion_release_not_draft"):
                self.promotion.download_draft_assets(
                    root=root,
                    repository=self.promo_tests.REPOSITORY,
                    tag=self.promo_tests.TAG,
                    output_dir=root / "published_rejected",
                    runner=make_runner(is_draft=False),
                )

            with self.assertRaisesRegex(self.promotion.PromotionError, "promotion_checksums_invalid"):
                self.promotion.download_draft_assets(
                    root=root,
                    repository=self.promo_tests.REPOSITORY,
                    tag=self.promo_tests.TAG,
                    output_dir=root / "backslash_rejected",
                    runner=make_runner(tamper_sums="0" * 64 + "  ..\\escape.whl\n"),
                )
            self.assertFalse((root / "backslash_rejected").exists())

            with self.assertRaisesRegex(self.promotion.PromotionError, "promotion_checksum_mismatch"):
                self.promotion.download_draft_assets(
                    root=root,
                    repository=self.promo_tests.REPOSITORY,
                    tag=self.promo_tests.TAG,
                    output_dir=root / "digest_rejected",
                    runner=make_runner(tamper_sums="0" * 64 + "  core/agent_memory_sidecar-0.3.7-py3-none-any.whl\n"),
                )
            self.assertFalse((root / "digest_rejected").exists())

    def test_allow_ancestor_main_accepts_ancestor_and_rejects_non_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset_dir = self.promo_tests.make_fixture(root)
            base_runner = self.promo_tests.FakeRunner(self.promotion, asset_dir)
            newer_main = "c" * 40
            unrelated_main = "d" * 40

            def make_ancestor_runner(remote_main_sha: str, is_ancestor: bool):
                def ancestor_runner(command: list[str], cwd: Path) -> str:
                    if command[:3] == ["git", "ls-remote", "origin"] and "refs/heads/main" in command:
                        return f"{remote_main_sha}\trefs/heads/main"
                    if command[:3] == ["git", "merge-base", "--is-ancestor"]:
                        if is_ancestor and command[3] == self.promo_tests.COMMIT and command[4] == remote_main_sha:
                            return ""
                        raise self.promotion.PromotionError("promotion_command_failed:git:not ancestor")
                    return base_runner(command, cwd)

                return ancestor_runner

            with self.assertRaisesRegex(self.promotion.PromotionError, "promotion_remote_main_mismatch"):
                self.promotion.inspect_plan(
                    root=root,
                    asset_dir=asset_dir,
                    repository=self.promo_tests.REPOSITORY,
                    tag=self.promo_tests.TAG,
                    expected_commit=self.promo_tests.COMMIT,
                    runner=make_ancestor_runner(newer_main, True),
                    allow_ancestor_main=False,
                )

            plan = self.promotion.inspect_plan(
                root=root,
                asset_dir=asset_dir,
                repository=self.promo_tests.REPOSITORY,
                tag=self.promo_tests.TAG,
                expected_commit=self.promo_tests.COMMIT,
                runner=make_ancestor_runner(newer_main, True),
                allow_ancestor_main=True,
            )
            self.assertEqual("authorization_required", plan["status"])

            with self.assertRaisesRegex(self.promotion.PromotionError, "promotion_command_failed:git:not ancestor"):
                self.promotion.inspect_plan(
                    root=root,
                    asset_dir=asset_dir,
                    repository=self.promo_tests.REPOSITORY,
                    tag=self.promo_tests.TAG,
                    expected_commit=self.promo_tests.COMMIT,
                    runner=make_ancestor_runner(unrelated_main, False),
                    allow_ancestor_main=True,
                )


if __name__ == "__main__":
    unittest.main()

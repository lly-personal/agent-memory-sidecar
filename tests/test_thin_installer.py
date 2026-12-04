from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py"


def _load_installer():
    spec = importlib.util.spec_from_file_location("thin_installer_mod", INSTALLER)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["thin_installer_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ThinInstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_installer()

    def _fake_runner(
        self,
        *,
        is_draft: bool = False,
        is_prerelease: bool = False,
        is_immutable: bool = True,
        tamper_wheel: bool = False,
        unsafe_checksum_path: bool = False,
        tag_commit_override: str | None = None,
        annotated_tag: bool = True,
        extra_unmanifested_wheel: bool = False,
        omit_wheel_from_manifest: bool = False,
        setup_returncode: int = 0,
        setup_stdout: str | None = None,
        calls: list[list[str]] | None = None,
    ):
        tag = "v2.0.0"
        commit = "a" * 40
        tag_obj_sha = "b" * 40
        resolved_commit = tag_commit_override or commit
        wheel_bytes = b"synthetic-wheel-bytes"
        wheel_sha = _sha256(wheel_bytes)
        wheel_name = "agent_memory_sidecar-2.0.0-py3-none-any.whl"
        extra_bytes = b"extra-wheel-bytes"
        extra_sha = _sha256(extra_bytes)
        extra_name = "agent_memory_sidecar-9.9.9-py3-none-any.whl"
        artifacts = [] if omit_wheel_from_manifest else [{"path": f"core/{wheel_name}", "bytes": len(wheel_bytes), "sha256": wheel_sha}]
        manifest = {
            "contract_version": "agent_memory_public_release_manifest_v1",
            "status": "public_artifact_verified",
            "source": {
                "repository": "https://github.com/lly-personal/agent-memory-sidecar",
                "ref": tag,
                "commit": commit,
            },
            "versions": {"core": "2.0.0", "plugin": "2.0.0"},
            "artifacts": artifacts,
        }
        manifest_bytes = json.dumps(manifest).encode("utf-8")
        manifest_sha = _sha256(manifest_bytes)

        def runner(command: list[str]) -> subprocess.CompletedProcess[str]:
            if calls is not None:
                calls.append(list(command))
            if command[:3] == ["gh", "release", "list"]:
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps([{"tagName": tag}]), stderr="")
            if command[:3] == ["gh", "release", "view"]:
                payload = {
                    "tagName": tag,
                    "isDraft": is_draft,
                    "isPrerelease": is_prerelease,
                    "isImmutable": is_immutable,
                    "assets": [],
                }
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps(payload), stderr="")
            if command[:2] == ["gh", "api"] and "/git/ref/tags/" in command[2]:
                obj = {"type": "tag", "sha": tag_obj_sha} if annotated_tag else {"type": "commit", "sha": resolved_commit}
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"object": obj}), stderr="")
            if command[:2] == ["gh", "api"] and f"/git/tags/{tag_obj_sha}" in command[2]:
                return subprocess.CompletedProcess(
                    command, 0, stdout=json.dumps({"object": {"type": "commit", "sha": resolved_commit}}), stderr=""
                )
            if command[:3] == ["gh", "release", "download"]:
                out_dir = Path(command[command.index("--dir") + 1])
                (out_dir / wheel_name).write_bytes(b"TAMPERED" if tamper_wheel else wheel_bytes)
                (out_dir / "release-manifest.json").write_bytes(manifest_bytes)
                rel_path = "../escape.whl" if unsafe_checksum_path else f"core/{wheel_name}"
                sums = f"{wheel_sha}  {rel_path}\n{manifest_sha}  release-manifest.json\n"
                if extra_unmanifested_wheel:
                    (out_dir / extra_name).write_bytes(extra_bytes)
                    sums += f"{extra_sha}  core/{extra_name}\n"
                (out_dir / "SHA256SUMS").write_text(sums, encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            if "-m" in command and "pip" in command:
                return subprocess.CompletedProcess(command, 0, stdout="Successfully installed", stderr="")
            if "setup" in command:
                out_text = setup_stdout if setup_stdout is not None else json.dumps({"status": "ok", "applied": "--apply" in command})
                return subprocess.CompletedProcess(command, setup_returncode, stdout=out_text, stderr="")
            if "doctor" in command:
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"status": "ok"}), stderr="")
            raise AssertionError(f"unexpected command: {command}")

        return runner

    def test_resolve_verifies_immutable_release_annotated_tag_and_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release"
            res = self.mod.resolve_release(output=out, runner=self._fake_runner(annotated_tag=True))
            self.assertEqual("verified", res["status"])
            self.assertEqual("v2.0.0", res["tag"])
            self.assertEqual("a" * 40, res["commit"])
            self.assertTrue(Path(res["wheel"]).is_file())

    def test_resolve_selects_only_manifest_wheel_ignoring_extra_wheel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release"
            res = self.mod.resolve_release(output=out, runner=self._fake_runner(extra_unmanifested_wheel=True))
            self.assertTrue(res["wheel"].endswith("agent_memory_sidecar-2.0.0-py3-none-any.whl"))

    def test_resolve_rejects_draft_mutable_tampered_commit_mismatch_and_traversal(self) -> None:
        cases = [
            ({"is_draft": True}, "release_not_stable"),
            ({"is_prerelease": True}, "release_not_stable"),
            ({"is_immutable": False}, "release_not_immutable"),
            ({"tag_commit_override": "c" * 40}, "manifest_commit_mismatch"),
            ({"tamper_wheel": True}, "asset_checksum_mismatch"),
            ({"unsafe_checksum_path": True}, "checksums_path_unsafe"),
            ({"omit_wheel_from_manifest": True}, "manifest_artifacts_invalid"),
        ]
        for kwargs, code in cases:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "release"
                with self.assertRaisesRegex(self.mod.InstallError, code):
                    self.mod.resolve_release(output=out, runner=self._fake_runner(**kwargs))
                self.assertFalse(out.exists())

    def test_bootstrap_dry_run_does_not_mutate_environment(self) -> None:
        calls: list[list[str]] = []
        res = self.mod.bootstrap(apply=False, runner=self._fake_runner(calls=calls))
        self.assertEqual("planned", res["status"])
        self.assertIsNone(res["setup"])
        self.assertFalse(any("pip" in c for c in calls))

    def test_bootstrap_l1_only_installs_wheel_without_touching_codex_setup(self) -> None:
        calls: list[list[str]] = []
        res = self.mod.bootstrap(apply=True, l1_only=True, runner=self._fake_runner(calls=calls))
        self.assertEqual("installed_l1_only", res["status"])
        self.assertTrue(any("pip" in c and "install" in c for c in calls))
        self.assertFalse(any("setup" in c or "doctor" in c for c in calls))

    def test_bootstrap_installs_verified_wheel_and_runs_setup_and_doctor(self) -> None:
        calls: list[list[str]] = []
        res = self.mod.bootstrap(apply=True, runner=self._fake_runner(calls=calls))
        self.assertEqual("installed", res["status"])
        self.assertEqual("ok", res["doctor"]["status"])
        self.assertTrue(any("pip" in c and "install" in c for c in calls))
        self.assertTrue(any("setup" in c and "--apply" in c for c in calls))
        self.assertTrue(any("doctor" in c for c in calls))

    def test_bootstrap_preserves_setup_failure_detail_with_post_install_status(self) -> None:
        detail = {"status": "error", "error": {"code": "migration_required", "upgrade_bridge": "v0.8.0"}}
        runner = self._fake_runner(setup_returncode=1, setup_stdout=json.dumps(detail))
        stderr = io.StringIO()
        with patch.object(self.mod, "_run", side_effect=runner), redirect_stderr(stderr):
            rc = self.mod.main(["bootstrap", "--apply"])
        self.assertEqual(1, rc)
        payload = json.loads(stderr.getvalue())
        self.assertEqual("installed_setup_failed", payload["status"])
        self.assertEqual("core_setup_failed", payload["error"])
        self.assertEqual("v0.8.0", payload["detail"]["error"]["upgrade_bridge"])


if __name__ == "__main__":
    unittest.main()

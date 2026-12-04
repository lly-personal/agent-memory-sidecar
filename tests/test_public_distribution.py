from __future__ import annotations

import gzip
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RELEASE_BUILDER = ROOT / "scripts" / "build_release_artifacts.py"
DOC_LINK_CHECKER = ROOT / "scripts" / "check_doc_links.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class PublicDistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.release = load_module("public_release_builder", RELEASE_BUILDER)
        cls.doc_links = load_module("public_doc_link_checker", DOC_LINK_CHECKER)
        cls.head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True
        ).stdout.strip()

    def test_release_archive_rejects_directory_symlink_alias(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            physical = root / "physical"
            physical.mkdir()
            (physical / "outside.txt").write_text("outside", encoding="utf-8")
            safe = root / "safe"
            safe.mkdir()
            (safe / "inside.txt").write_text("inside", encoding="utf-8")
            nested_alias = safe / "nested-alias"
            try:
                nested_alias.symlink_to(physical, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symbolic links unavailable: {exc}")
            with self.assertRaisesRegex(self.release.ReleaseError, "release_alias_forbidden"):
                self.release._archive_files([safe], root)

    def test_component_versions_and_release_boundaries_are_consistent(self) -> None:
        facts = self.release.version_facts(ROOT)
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        codex_plugin = json.loads(
            (ROOT / "plugins/agent-memory-sidecar/.codex-plugin/plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(pyproject["version"], facts["core"])
        self.assertEqual(codex_plugin["version"], facts["plugin"])
        self.assertEqual({"core", "plugin"}, set(facts))
        sync_mod = load_module("sync_release_versions_check", ROOT / "scripts" / "sync_release_versions.py")
        sync_result = sync_mod.sync_versions(ROOT, apply=False)
        self.assertEqual("ok", sync_result["status"], sync_result)
        self.assertEqual(facts, sync_result["versions"])
        self.assertFalse((ROOT / ".agents" / "skills" / "agent-memory-bootstrap-anchor").exists())

    def test_public_context_preserves_active_rationale_and_archive_boundary(self) -> None:
        decision = ROOT / "docs/decisions/0058-persistent-runtime-journal.zh.md"
        v2_adr = ROOT / "docs/decisions/0085-v2-ablation-and-core-convergence.zh.md"
        docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        active_documents = set(self.doc_links.ACTIVE_DOCUMENTS)
        self.assertTrue(decision.is_file())
        self.assertTrue(v2_adr.is_file())
        self.assertIn(decision, active_documents)
        self.assertIn(v2_adr, active_documents)
        self.assertLessEqual(set((ROOT / "docs/decisions").glob("*.md")), active_documents)
        self.assertIn("冻结的私有工程归档", docs_index)
        self.assertIn("ADR 0052", docs_index)
        self.assertIn("ADR 0061", docs_index)
        self.assertIn("cross-session key memory continuity", agents)
        self.assertIn("Historical archives can", agents)
        self.assertIn("real Codex Desktop new-task check", agents)

    def test_public_active_marker_requires_tracked_ancestral_release(self) -> None:
        repository_url = "https://github.com/example/agent-memory-sidecar"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public_root = root / "public"
            public_root.mkdir()
            (public_root / "README.md").write_text("# Synthetic public repo\n", encoding="utf-8")
            for command in (
                ["git", "init", "-b", "main"],
                ["git", "config", "user.name", "Public Authority Test"],
                ["git", "config", "user.email", "public-authority@example.invalid"],
                ["git", "add", "."],
                ["git", "commit", "-m", "Synthetic public snapshot"],
                ["git", "remote", "add", "origin", repository_url + ".git"],
                ["git", "tag", "v0.3.0"],
            ):
                subprocess.run(command, cwd=public_root, check=True, capture_output=True)
            initial_commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=public_root, check=True, capture_output=True, text=True
            ).stdout.strip()
            marker = {
                "contract_version": "agent_memory_public_authority_v1",
                "status": "public_active",
                "repository": repository_url,
                "engineering_source_commit": "a" * 40,
                "initial_public_release": {
                    "ref": "v0.3.0",
                    "commit": initial_commit,
                    "snapshot_sha256": "b" * 64,
                },
                "activated_at": "2026-08-14T00:00:00Z",
            }
            marker_path = public_root / "PUBLIC_AUTHORITY.json"
            marker_path.write_text(json.dumps(marker), encoding="utf-8")
            with self.assertRaisesRegex(self.release.ReleaseError, "release_authority_marker_untracked"):
                self.release.resolve_release_authority(
                    root=public_root, repository_url=repository_url, source_ref="v0.3.0", commit=initial_commit
                )
            subprocess.run(["git", "add", "PUBLIC_AUTHORITY.json"], cwd=public_root, check=True)
            subprocess.run(["git", "commit", "-m", "Activate"], cwd=public_root, check=True, capture_output=True)
            active_commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=public_root, check=True, capture_output=True, text=True
            ).stdout.strip()
            authority = self.release.resolve_release_authority(
                root=public_root, repository_url=repository_url, source_ref="v2.0.0", commit=active_commit
            )
            self.assertEqual("public_active", authority["authority_epoch"])
            (public_root / "PUBLIC_EXPORT_RECEIPT.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(self.release.ReleaseError, "release_legacy_export_receipt_forbidden"):
                self.release.resolve_release_authority(
                    root=public_root, repository_url=repository_url, source_ref="v2.0.0", commit=active_commit
                )

    def test_release_workflow_is_public_only_and_stops_at_complete_draft(self) -> None:
        workflow = (ROOT / ".github/workflows/release-artifacts.yml").read_text(encoding="utf-8")
        self.assertIn("github.event.repository.visibility == 'public'", workflow)
        self.assertLess(workflow.index("gh release create"), workflow.index("gh release upload"))
        self.assertNotIn("gh release edit", workflow)

    def test_native_discovery_surfaces_share_single_thin_anchor(self) -> None:
        paths = [ROOT / "package.json", ROOT / ".claude-plugin/marketplace.json", ROOT / "plugins/agent-memory-sidecar"]
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / "native.zip"
            self.release.deterministic_zip(output=archive_path, root=ROOT, files=paths, generated={})
            installed = Path(temporary) / "installed"
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(installed)
            plugin = installed / "plugins/agent-memory-sidecar"
            codex = json.loads((plugin / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            claude = json.loads((plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
            for key in ("name", "version", "skills"):
                self.assertEqual(codex[key], claude[key])
            marketplace = json.loads((installed / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
            native = json.loads((installed / "package.json").read_text(encoding="utf-8"))
            expected = {(plugin / "skills/agent-memory-bootstrap-anchor").resolve()}
            self.assertEqual(expected, {(installed / p).resolve() for p in native["pi"]["skills"]})
            self.assertNotIn("extensions", native["pi"])
            self.assertEqual(expected, {(installed / p).resolve() for p in marketplace["plugins"][0]["skills"]})
            self.assertTrue((plugin / "skills/agent-memory-bootstrap-anchor/scripts/install.py").is_file())

    def test_sdist_normalization_is_reproducible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = (root / "one.tar.gz", root / "two.tar.gz")
            for index, path in enumerate(paths):
                with path.open("wb") as raw, gzip.GzipFile(filename="source.tar", mode="wb", fileobj=raw, mtime=100 + index) as compressed, tarfile.open(fileobj=compressed, mode="w") as archive:
                    info = tarfile.TarInfo("package/file.txt")
                    payload = b"same bytes"
                    info.size = len(payload)
                    info.mtime = 200 + index
                    archive.addfile(info, io.BytesIO(payload))
                self.release.normalize_sdist(path, source_date_epoch=300)
            self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())

    def test_release_archive_prunes_untracked_noise_and_rejects_tracked_noise(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            cache = source / "__pycache__"
            cache.mkdir(parents=True)
            safe = source / "safe.py"
            safe.write_text("safe\n", encoding="utf-8")
            (cache / "safe.cpython-313.pyc").write_bytes(b"ignored cache")
            (source / "execution.log").write_text("ignored log\n", encoding="utf-8")
            (source / "private.sqlite").write_bytes(b"ignored db")
            (source / "local_untracked.txt").write_text("ignored untracked\n", encoding="utf-8")
            self.assertEqual([safe], self.release._archive_files([source], root, tracked_files={"source/safe.py"}))
            self.assertEqual(
                [source / "local_untracked.txt", safe],
                self.release._archive_files([source], root),
            )
            (source / "local_untracked.txt").unlink()
            (source / "private.sqlite").unlink()
            subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "add", "--force", "."], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(self.release.ReleaseError, "release_tracked_noise_forbidden"):
                self.release.validate_tracked_noise(root=root)

    @unittest.skipUnless(
        os.environ.get("AGENT_MEMORY_PUBLIC_RELEASE_SMOKE") == "1",
        "positive release smoke runs in its dedicated CI job",
    )
    def test_positive_public_release_lane(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        version = project["version"]
        source_ref = f"v{version}"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public_root = root / "public"
            repository_url = project["urls"]["Homepage"]
            subprocess.run(["git", "clone", "--no-hardlinks", str(ROOT), str(public_root)], check=True, capture_output=True)
            for cmd in (["git", "remote", "set-url", "origin", repository_url + ".git"], ["git", "tag", "--force", source_ref]):
                subprocess.run(cmd, cwd=public_root, check=True, capture_output=True)
            release_root = public_root / "dist" / "release"
            manifest = self.release.build(
                output=release_root, repository_url=repository_url, source_ref=source_ref, root=public_root
            )
            self.assertEqual("public_artifact_verified", manifest["status"])
            self.assertTrue(all(manifest["verification"].values()))
            portable = release_root / f"agent-memory-portable-{version}.zip"
            with zipfile.ZipFile(portable) as archive:
                self.assertIn(
                    "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py",
                    archive.namelist(),
                )
            for line in (release_root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
                expected, relative = line.split("  ", 1)
                self.assertEqual(expected, self.release.digest(release_root / relative))


if __name__ == "__main__":
    unittest.main()

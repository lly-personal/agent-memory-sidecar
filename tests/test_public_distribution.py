from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "build_release_artifacts.py"
SYNCER = ROOT / "scripts" / "sync_release_versions.py"
INSTALLER = ROOT / "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class PublicDistributionTests(unittest.TestCase):
    def test_single_source_versions_are_aligned(self) -> None:
        res = subprocess.run(
            [sys.executable, "-B", str(SYNCER), "--check", "--root", str(ROOT)],
            capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
        )
        self.assertEqual(0, res.returncode, res.stderr or res.stdout)
        payload = json.loads(res.stdout)
        self.assertEqual("ok", payload["status"])
        self.assertEqual([], payload["changed_or_drifted"])

    @unittest.skipUnless(
        os.environ.get("AGENT_MEMORY_PUBLIC_RELEASE_SMOKE") == "1",
        "Set AGENT_MEMORY_PUBLIC_RELEASE_SMOKE=1 to run full wheel/sdist release smoke",
    )
    def test_positive_public_release_lane(self) -> None:
        builder = _load_module("build_release_mod", BUILDER)
        installer = _load_module("thin_install_smoke_mod", INSTALLER)
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        tag = f"v{version}"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release"
            manifest = builder.build_release_artifacts(
                output=out,
                repository_url="https://github.com/lly-personal/agent-memory-sidecar",
                source_ref=tag,
                root=ROOT,
                allow_dirty=True,
            )
            self.assertEqual("public_artifact_verified", manifest["status"])
            self.assertTrue((out / "SHA256SUMS").is_file())
            self.assertTrue((out / "release-manifest.json").is_file())
            commit = manifest["source"]["commit"]

            def fake_gh(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                if cmd[:3] == ["gh", "release", "view"]:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps({
                        "tagName": tag, "isDraft": False, "isPrerelease": False, "isImmutable": True, "assets": [],
                    }), "")
                if cmd[:2] == ["gh", "api"] and "/git/ref/tags/" in cmd[2]:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps({"object": {"type": "commit", "sha": commit}}), "")
                if cmd[:3] == ["gh", "release", "download"]:
                    dst = Path(cmd[cmd.index("--dir") + 1])
                    for item in out.iterdir():
                        shutil.copy2(item, dst / item.name)
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                raise AssertionError(f"unexpected command: {cmd}")

            resolved = installer.resolve_release(output=Path(tmp) / "consumed", version=tag, runner=fake_gh)
            self.assertEqual("verified", resolved["status"])
            self.assertEqual(commit, resolved["commit"])
            self.assertTrue(Path(resolved["wheel"]).is_file())


if __name__ == "__main__":
    unittest.main()

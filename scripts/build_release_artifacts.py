#!/usr/bin/env python3
"""Minimal deterministic release builder: wheel + sdist + release-manifest.json + SHA256SUMS."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import venv
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_CONTRACT = "agent_memory_public_release_manifest_v1"
GITHUB_REPO_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SAFE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


class ReleaseError(ValueError):
    pass


def _req(cond: bool, code: str) -> None:
    if not cond:
        raise ReleaseError(code)


def _run(cmd: list[str], *, cwd: Path = ROOT, timeout: int = 240) -> str:
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if res.returncode != 0:
        raise ReleaseError(f"command_failed:{cmd[0]}:{(res.stderr or res.stdout).strip()[:300]}")
    return res.stdout


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_release_artifacts(
    *,
    output: Path,
    repository_url: str,
    source_ref: str,
    root: Path = ROOT,
    allow_dirty: bool = False,
) -> dict[str, Any]:
    repo = root.resolve()
    out = output.expanduser().resolve()
    _req(GITHUB_REPO_RE.fullmatch(repository_url.rstrip("/")) is not None, "invalid_repository_url")
    _req(SAFE_REF_RE.fullmatch(source_ref) is not None, "invalid_source_ref")
    _req(not out.exists() or not any(out.iterdir()), "output_dir_not_empty")

    if not allow_dirty:
        dirty = _run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=repo).strip()
        _req(dirty == "", "working_tree_dirty")

    commit = _run(["git", "rev-parse", "HEAD"], cwd=repo).strip().lower()
    _req(SHA40_RE.fullmatch(commit) is not None, "invalid_commit")

    version = str(tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"])
    if source_ref.startswith("v"):
        _req(source_ref == f"v{version}", "source_ref_version_mismatch")
    changelog = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    _req(f"## {version} " in changelog or f"## {version}\n" in changelog, "changelog_version_missing")

    # Verify single-source version alignment across manifests & README.
    sync_out = _run([sys.executable, "-B", str(repo / "scripts" / "sync_release_versions.py"), "--check", "--root", str(repo)], cwd=repo)
    _req(json.loads(sync_out).get("status") == "ok", "version_sync_drifted")

    out.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="am-release-"))
    try:
        dist_dir = stage / "dist"
        dist_dir.mkdir()
        _run([sys.executable, "-m", "build", "--sdist", "--wheel", "--outdir", str(dist_dir)], cwd=repo)
        wheels = sorted(dist_dir.glob("*.whl"))
        sdists = sorted(dist_dir.glob("*.tar.gz"))
        _req(len(wheels) == 1 and len(sdists) == 1, "expected_single_wheel_and_sdist")
        wheel, sdist = wheels[0], sdists[0]
        with tarfile.open(sdist, "r:gz") as tf:
            sdist_names = tf.getnames()
        _req(any(n.endswith("skills/lly-memory/SKILL.md") for n in sdist_names), "sdist_skill_missing")

        # Smoke-test built wheel & self-contained -B -S skill entrypoint in isolated venv.
        venv_dir = stage / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
        vpy = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        _run([str(vpy), "-m", "pip", "install", "--no-deps", str(wheel)], cwd=stage)
        _run([str(vpy), "-B", "-m", "agent_memory_sidecar", "--version"], cwd=stage)
        skill_root = stage / "skills"
        _run([
            str(vpy), "-B", "-c",
            "from pathlib import Path; import sys; from agent_memory_sidecar.setup import install_skill; "
            "install_skill(root=Path(sys.argv[1]))",
            str(skill_root),
        ], cwd=stage)
        entry = skill_root / "lly-memory" / "scripts" / "agent-memory.py"
        _req(entry.is_file(), "skill_entry_missing")
        smoke_env = {**os.environ, "AGENT_MEMORY_STATE_DIR": str(stage / "state")}
        smoke = subprocess.run(
            [str(vpy), "-B", "-S", str(entry), "rule", "list"],
            cwd=str(stage), env=smoke_env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        _req(smoke.returncode == 0 and json.loads(smoke.stdout).get("status") == "ok", "skill_smoke_failed")

        # Copy verified packages into output directory.
        out_wheel = out / wheel.name
        out_sdist = out / sdist.name
        shutil.copy2(wheel, out_wheel)
        shutil.copy2(sdist, out_sdist)

        artifacts = [
            {"path": out_wheel.name, "kind": "wheel", "size": out_wheel.stat().st_size, "sha256": _sha256(out_wheel)},
            {"path": out_sdist.name, "kind": "sdist", "size": out_sdist.stat().st_size, "sha256": _sha256(out_sdist)},
        ]
        manifest: dict[str, Any] = {
            "contract_version": MANIFEST_CONTRACT,
            "status": "public_artifact_verified",
            "version": version,
            "source": {
                "repository": repository_url.rstrip("/"),
                "ref": source_ref,
                "commit": commit,
            },
            "artifacts": artifacts,
        }
        manifest_path = out / "release-manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        sum_lines = [
            f"{_sha256(p)}  {p.name}"
            for p in sorted((out_wheel, out_sdist, manifest_path), key=lambda x: x.name)
        ]
        (out / "SHA256SUMS").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")
        return manifest
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build verified release wheel, sdist, manifest, and SHA256SUMS.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--source-ref", required=True)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = build_release_artifacts(
            output=args.output,
            repository_url=args.repository_url,
            source_ref=args.source_ref,
            root=args.root,
            allow_dirty=args.allow_dirty,
        )
        print(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (ReleaseError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "public_export_blocked", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

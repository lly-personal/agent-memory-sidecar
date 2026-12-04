#!/usr/bin/env python3
"""Single-source deterministic synchronizer for Core and Plugin versions (v2.0)."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.-]+)?$")


class VersionSyncError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VersionSyncError(message)


def read_current_versions(root: Path = ROOT) -> dict[str, str]:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    core = str(project["version"])
    codex_plugin = json.loads(
        (root / "plugins/agent-memory-sidecar/.codex-plugin/plugin.json").read_text(encoding="utf-8")
    )
    return {"core": core, "plugin": str(codex_plugin["version"])}


def _sub_once(text: str, pattern: str, replacement: str, label: str) -> str:
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    _require(count == 1, f"pattern_not_found:{label}")
    return updated


def _update_compatibility_table(text: str, core: str, plugin: str) -> str:
    row = f"| v{core} | {core} | {plugin} | retired | retired | retired | 3.11–3.13 |"
    existing = re.compile(rf"^\| v{re.escape(core)} \|.*$", re.MULTILINE)
    if existing.search(text):
        return existing.sub(row, text, count=1)
    header_marker = "|---|---:|---:|---:|---:|---:|---|\n"
    idx = text.find(header_marker)
    _require(idx != -1, "compatibility_table_header_missing")
    insert_at = idx + len(header_marker)
    return text[:insert_at] + row + "\n" + text[insert_at:]


def compute_expected_files(root: Path, *, core: str, plugin: str) -> dict[Path, bytes]:
    for name, value in (("core", core), ("plugin", plugin)):
        _require(SEMVER_RE.fullmatch(value) is not None, f"invalid_version:{name}:{value}")

    expected: dict[Path, bytes] = {}

    def text_of(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    def put_text(rel: str, content: str) -> None:
        expected[root / rel] = content.replace("\r\n", "\n").encode("utf-8")

    put_text("pyproject.toml", _sub_once(text_of("pyproject.toml"), r'^version\s*=\s*"[^"]+"', f'version = "{core}"', "pyproject.version"))
    put_text("src/agent_memory_sidecar/__init__.py", _sub_once(text_of("src/agent_memory_sidecar/__init__.py"), r'^__version__\s*=\s*"[^"]+"', f'__version__ = "{core}"', "init.__version__"))
    put_text("skills/lly-memory/SKILL.md", _sub_once(text_of("skills/lly-memory/SKILL.md"), r'^  version:\s*\S+', f"  version: {core}", "skills/lly-memory/SKILL.md"))
    for rel in (
        "plugins/agent-memory-sidecar/.codex-plugin/plugin.json",
        "plugins/agent-memory-sidecar/.claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
    ):
        put_text(rel, _sub_once(text_of(rel), r'"version"\s*:\s*"[^"]+"', f'"version": "{plugin}"', rel))
    put_text(".agents/plugins/marketplace.json", _sub_once(text_of(".agents/plugins/marketplace.json"), r'"ref"\s*:\s*"v[^"]+"', f'"ref": "v{core}"', ".agents/plugins/marketplace.json"))
    put_text("COMPATIBILITY.md", _update_compatibility_table(text_of("COMPATIBILITY.md"), core, plugin))

    readme = text_of("README.md")
    readme = _sub_once(readme, r"(codex plugin marketplace add lly-personal/agent-memory-sidecar --ref )v[0-9]+\.[0-9]+\.[0-9]+", rf"\g<1>v{core}", "README codex ref")
    readme = _sub_once(readme, r"(pi install git:github\.com/lly-personal/agent-memory-sidecar@)v[0-9]+\.[0-9]+\.[0-9]+", rf"\g<1>v{core}", "README pi ref")
    readme = _sub_once(readme, r"(claude plugin marketplace add https://github\.com/lly-personal/agent-memory-sidecar\.git#)v[0-9]+\.[0-9]+\.[0-9]+", rf"\g<1>v{core}", "README claude ref")
    readme = _sub_once(readme, r"(agent_memory_sidecar-)[0-9]+\.[0-9]+\.[0-9]+(-py3-none-any\.whl)", rf"\g<1>{core}\g<2>", "README wheel version")
    readme = _sub_once(readme, r"(install\.py bootstrap --version )v[0-9]+\.[0-9]+\.[0-9]+", rf"\g<1>v{core}", "README installer ref")
    put_text("README.md", readme)
    return expected


def _is_alias(path: Path) -> bool:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".sync-{path.name}-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def sync_versions(root: Path = ROOT, *, core: str | None = None, plugin: str | None = None, apply: bool = False) -> dict[str, Any]:
    current = read_current_versions(root)
    desired = {"core": core or current["core"], "plugin": plugin or current["plugin"]}
    expected = compute_expected_files(root, **desired)
    drifted: list[str] = []
    planned: list[tuple[Path, bytes]] = []
    for path, content in sorted(expected.items()):
        _require(not _is_alias(path), f"unsafe_repo_file:{path.relative_to(root).as_posix()}")
        prior = path.read_bytes() if path.exists() else None
        if prior != content:
            drifted.append(path.relative_to(root).as_posix())
            planned.append((path, content))
    if apply:
        for path, content in planned:
            _atomic_write_bytes(path, content)
    return {
        "status": "ok" if (apply or not drifted) else "drifted",
        "mode": "apply" if apply else "check",
        "versions": desired,
        "changed_or_drifted": sorted(drifted),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or synchronize single-source Core and Plugin versions.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--core", default=None)
    parser.add_argument("--plugin", default=None)
    args = parser.parse_args(argv)
    try:
        result = sync_versions(args.root.resolve(), core=args.core, plugin=args.plugin, apply=args.apply)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0 if result["status"] == "ok" else 1
    except (VersionSyncError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

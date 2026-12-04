from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import venv
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = "agent_memory_public_release_manifest_v1"
SOURCE_CONTRACT = "agent_memory_source_manifest_v1"
AUTHORITY_CONTRACT = "agent_memory_public_authority_v1"
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.-]+)?$")
GITHUB_REPOSITORY = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
ZIP_TIME = (2020, 1, 1, 0, 0, 0)
NOISE_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
NOISE_SUFFIXES = {".pyc", ".pyo", ".log", ".sqlite", ".db"}


class ReleaseError(ValueError):
    pass


def require(condition: bool, code: str) -> None:
    if not condition:
        raise ReleaseError(code)


def run(
    command: list[str],
    *,
    cwd: Path = ROOT,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    timeout: int = 300,
) -> str:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            input=input_text,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ReleaseError(f"release_command_timeout:{command[0]}") from exc
    require(len(result.stdout) <= 1_048_576 and len(result.stderr) <= 1_048_576, "release_command_output_too_large")
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise ReleaseError(f"release_command_failed:{command[0]}:{detail[-1] if detail else ''}")
    return result.stdout.strip()


def git(args: list[str], *, root: Path = ROOT) -> str:
    return run(["git", *args], cwd=root)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def version_facts(root: Path = ROOT) -> dict[str, str]:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    core = str(project["version"])
    init_text = (root / "src" / "agent_memory_sidecar" / "__init__.py").read_text(encoding="utf-8")
    init_match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', init_text, re.MULTILINE)
    require(init_match is not None and init_match.group(1) == core, "release_core_version_mismatch")
    codex_plugin = json.loads((root / "plugins/agent-memory-sidecar/.codex-plugin/plugin.json").read_text(encoding="utf-8"))
    plugin = str(codex_plugin["version"])
    claude_plugin = json.loads((root / "plugins/agent-memory-sidecar/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    require(
        all(claude_plugin[k] == codex_plugin[k] for k in ("name", "version", "skills")),
        "release_plugin_host_identity_mismatch",
    )
    claude_entry = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"]
    require(
        len(claude_entry) == 1
        and claude_entry[0]["source"] == "."
        and all(claude_entry[0][k] == codex_plugin[k] for k in ("name", "version"))
        and claude_entry[0]["skills"] == ["./plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor"],
        "release_claude_entry_mismatch",
    )
    facts = {"core": core, "plugin": plugin}
    require(all(VERSION.fullmatch(v) is not None for v in facts.values()), "release_component_version_invalid")
    compatibility = (root / "COMPATIBILITY.md").read_text(encoding="utf-8")
    expected_row = f"| v{core} | {core} | {plugin} | retired | retired | retired | 3.11–3.13 |"
    require(compatibility.count(expected_row) == 1, "release_compatibility_mismatch")
    return facts


def _repository_identity(remote: str) -> str:
    value = remote.strip().rstrip("/")
    if value.casefold().endswith(".git"):
        value = value[:-4]
    require(GITHUB_REPOSITORY.fullmatch(value) is not None, "release_origin_invalid")
    return value.casefold()


def validate_tracked_noise(*, root: Path) -> None:
    for raw in git(["ls-files", "-z"], root=root).split("\0"):
        if not raw:
            continue
        rel = Path(raw)
        require(
            not any(part in NOISE_PARTS for part in rel.parts)
            and rel.suffix.casefold() not in NOISE_SUFFIXES,
            "release_tracked_noise_forbidden",
        )


def validate_release_source(
    *, repository_url: str | None = None, source_ref: str | None = None, root: Path = ROOT
) -> tuple[str, dict[str, str]]:
    commit = git(["rev-parse", "HEAD"], root=root).casefold()
    require(SHA40.fullmatch(commit) is not None, "release_source_commit_invalid")
    require(git(["status", "--porcelain", "--untracked-files=all"], root=root) == "", "release_source_dirty")
    validate_tracked_noise(root=root)
    require((root / "LICENSE").is_file(), "release_license_missing")
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    require(isinstance(project.get("license"), str) and project["license"].strip(), "release_license_expression_missing")
    require(project.get("license-files") == ["LICENSE"], "release_license_files_invalid")
    versions = version_facts(root)
    if repository_url is not None or source_ref is not None:
        require(repository_url is not None and source_ref is not None, "release_source_identity_incomplete")
        require(_repository_identity(git(["remote", "get-url", "origin"], root=root)) == _repository_identity(repository_url), "release_origin_mismatch")
        require(source_ref == f"v{versions['core']}", "release_version_ref_mismatch")
        try:
            ref_commit = git(["rev-parse", "--verify", f"{source_ref}^{{commit}}"], root=root).casefold()
        except ReleaseError as exc:
            raise ReleaseError("release_source_ref_unresolved") from exc
        require(ref_commit == commit, "release_source_ref_mismatch")
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        require(re.search(rf"^## {re.escape(versions['core'])}(?:\s|$)", changelog, re.MULTILINE) is not None, "release_changelog_missing")
    return commit, versions


def resolve_release_authority(*, root: Path, repository_url: str, source_ref: str, commit: str) -> dict[str, Any]:
    del source_ref
    require(SHA40.fullmatch(commit) is not None, "release_source_commit_invalid")
    marker_path = root / "PUBLIC_AUTHORITY.json"
    require(marker_path.is_file(), "release_authority_marker_missing")
    _assert_physical(root, marker_path, regular_file=True)
    receipt_path = root / "PUBLIC_EXPORT_RECEIPT.json"
    require(not receipt_path.exists() and not receipt_path.is_symlink(), "release_legacy_export_receipt_forbidden")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseError("release_authority_marker_invalid") from exc
    require(isinstance(marker, dict), "release_authority_marker_invalid")
    try:
        marker_repo = _repository_identity(str(marker.get("repository", "")))
    except ReleaseError as exc:
        raise ReleaseError("release_authority_marker_invalid") from exc
    require(
        set(marker) == {"contract_version", "status", "repository", "engineering_source_commit", "initial_public_release", "activated_at"}
        and marker.get("contract_version") == AUTHORITY_CONTRACT
        and marker.get("status") == "public_active"
        and marker_repo == _repository_identity(repository_url)
        and SHA40.fullmatch(str(marker.get("engineering_source_commit", ""))) is not None,
        "release_authority_marker_invalid",
    )
    initial = marker.get("initial_public_release")
    require(
        isinstance(initial, dict)
        and set(initial) == {"ref", "commit", "snapshot_sha256"}
        and SAFE_REF.fullmatch(str(initial.get("ref", ""))) is not None
        and str(initial.get("ref", "")).startswith("v")
        and SHA40.fullmatch(str(initial.get("commit", ""))) is not None
        and SHA64.fullmatch(str(initial.get("snapshot_sha256", ""))) is not None,
        "release_authority_marker_invalid",
    )
    activated_at = str(marker.get("activated_at", ""))
    try:
        datetime.strptime(activated_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ReleaseError("release_authority_marker_invalid") from exc
    tracked = set(filter(None, git(["ls-files"], root=root).splitlines()))
    require("PUBLIC_AUTHORITY.json" in tracked, "release_authority_marker_untracked")
    try:
        initial_commit = git(["rev-parse", "--verify", f"{initial['ref']}^{{commit}}"], root=root).casefold()
    except ReleaseError as exc:
        raise ReleaseError("release_authority_initial_ref_unresolved") from exc
    require(initial_commit == initial["commit"], "release_authority_initial_ref_mismatch")
    require(initial_commit != commit, "release_authority_cutover_not_after_release")
    try:
        git(["merge-base", "--is-ancestor", initial_commit, commit], root=root)
    except ReleaseError as exc:
        raise ReleaseError("release_authority_ancestry_invalid") from exc
    return {
        "authority_epoch": "public_active",
        "engineering_source_commit": marker["engineering_source_commit"],
        "initial_public_release": initial,
        "activated_at": activated_at,
    }


def _is_reparse(value: os.stat_result) -> bool:
    return bool(getattr(value, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _assert_physical(root: Path, path: Path, *, regular_file: bool) -> None:
    logical_root = Path(os.path.abspath(root))
    logical = Path(os.path.abspath(path))
    try:
        relative = logical.relative_to(logical_root)
    except ValueError as exc:
        raise ReleaseError("release_path_escaped") from exc
    cursor = logical_root
    root_stat = cursor.lstat()
    require(stat.S_ISDIR(root_stat.st_mode) and not stat.S_ISLNK(root_stat.st_mode) and not _is_reparse(root_stat), "release_root_unsafe")
    for index, part in enumerate(relative.parts):
        cursor = cursor / part
        value = cursor.lstat()
        last = index == len(relative.parts) - 1
        require(not stat.S_ISLNK(value.st_mode) and not _is_reparse(value), "release_alias_forbidden")
        if last and regular_file:
            require(stat.S_ISREG(value.st_mode) and value.st_nlink == 1, "release_file_unsafe")
        else:
            require(stat.S_ISDIR(value.st_mode), "release_directory_unsafe")
    require(logical.resolve().is_relative_to(logical_root.resolve()), "release_path_escaped")


def _archive_files(paths: Iterable[Path], root: Path, *, tracked_files: set[str] | None = None) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        _assert_physical(root, path, regular_file=path.is_file())
        if path.is_dir():
            candidates: list[Path] = []

            def failed(exc: OSError) -> None:
                raise ReleaseError("release_directory_unreadable") from exc

            for current_raw, directory_names, file_names in os.walk(path, topdown=True, onerror=failed, followlinks=False):
                current = Path(current_raw)
                _assert_physical(root, current, regular_file=False)
                kept = []
                for name in sorted(directory_names):
                    if name in NOISE_PARTS:
                        continue
                    _assert_physical(root, current / name, regular_file=False)
                    kept.append(name)
                directory_names[:] = kept
                for name in sorted(file_names):
                    item = current / name
                    if item.suffix.casefold() in NOISE_SUFFIXES:
                        continue
                    if tracked_files is not None and item.relative_to(root).as_posix() not in tracked_files:
                        continue
                    candidates.append(item)
        else:
            candidates = [path]
        for candidate in candidates:
            rel = candidate.relative_to(root)
            if tracked_files is not None and rel.as_posix() not in tracked_files:
                continue
            _assert_physical(root, candidate, regular_file=True)
            require(not any(p in NOISE_PARTS for p in rel.parts) and rel.suffix.casefold() not in NOISE_SUFFIXES, "release_noise_forbidden")
            files.append(candidate)
    return sorted(set(files), key=lambda item: item.relative_to(root).as_posix())


def deterministic_zip(*, output: Path, root: Path, files: Iterable[Path], generated: dict[str, bytes], tracked_files: set[str] | None = None) -> None:
    entries = [(path.relative_to(root).as_posix(), path.read_bytes()) for path in _archive_files(files, root, tracked_files=tracked_files)]
    entries.extend((name, data) for name, data in generated.items())
    names = [name for name, _ in entries]
    require(len(names) == len(set(names)), "release_archive_duplicate")
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)


def _python_in_venv(root: Path) -> Path:
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def smoke_install(wheel: Path) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        env_dir = Path(temporary) / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
        py = _python_in_venv(env_dir)
        run([str(py), "-m", "pip", "install", "--no-deps", str(wheel)], cwd=env_dir)
        out = run([str(py), "-m", "agent_memory_sidecar", "--help"], cwd=env_dir)
        require("agent-memory" in out and "sync" in out and "rule" in out and "doctor" in out, "release_cli_smoke_failed")
        skills = Path(temporary) / "skills"
        run([str(py), "-B", "-c", "from pathlib import Path; import sys; from agent_memory_sidecar.skill import install_skill; install_skill(root=Path(sys.argv[1]))", str(skills)], cwd=env_dir)
        skill_out = run(
            [str(py), "-B", "-S", str(skills / "lly-memory" / "scripts" / "agent-memory.py"), "--help"],
            cwd=Path(temporary),
            env={k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}},
        )
        require("{rule,digest,doctor}" in skill_out, "release_installed_skill_cli_smoke_failed")


def smoke_install_sdist(sdist: Path) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        env_dir = Path(temporary) / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
        py = _python_in_venv(env_dir)
        run([str(py), "-m", "pip", "install", "--no-deps", str(sdist)], cwd=env_dir)
        out = run([str(py), "-m", "agent_memory_sidecar", "--help"], cwd=env_dir)
        require("agent-memory" in out and "doctor" in out, "release_sdist_smoke_failed")


def inspect_core_archives(wheel: Path, sdist: Path, version: str) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        require(any(n.endswith("agent_memory_sidecar/cli.py") for n in names), "release_wheel_core_missing")
        require(not any("plugins/" in n or "global-owner-scout" in n for n in names), "release_wheel_boundary_invalid")
        meta_name = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
        require(meta_name is not None, "release_wheel_metadata_missing")
        meta = archive.read(meta_name).decode("utf-8", errors="replace")
        require(f"Version: {version}" in meta and "License-Expression:" in meta and "License-File: LICENSE" in meta, "release_wheel_metadata_invalid")
    with tarfile.open(sdist, "r:gz") as archive:
        names = archive.getnames()
        require(any(n.endswith("/LICENSE") for n in names) and any(n.endswith("/src/agent_memory_sidecar/cli.py") for n in names), "release_sdist_core_missing")
        forbidden = ("/tests/", "/plugins/", "/.agents/", "/docs/", "/scripts/", "/skills/", "/specs/")
        require(not any(any(tok in f"/{n}" for tok in forbidden) for n in names), "release_sdist_boundary_invalid")


def build_core_archives(*, root: Path, output: Path, source_date_epoch: str) -> None:
    index = [line for line in git(["ls-files", "-s"], root=root).splitlines() if line]
    require(not any(line.startswith("120000 ") for line in index), "release_tracked_symlink_forbidden")
    tracked = [line.split("\t", 1)[1] for line in index]
    require(bool(tracked), "release_tracked_source_missing")
    with tempfile.TemporaryDirectory() as temporary:
        build_root = Path(temporary) / "source"
        for raw in tracked:
            src = root / raw
            if not src.is_file():
                continue
            _assert_physical(root, src, regular_file=True)
            dst = build_root / raw
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        env = {**os.environ, "SOURCE_DATE_EPOCH": source_date_epoch, "PYTHONHASHSEED": "0"}
        run([sys.executable, "-m", "build", "--sdist", "--wheel", "--outdir", str(output)], cwd=build_root, env=env)
        sdists = list(output.glob("*.tar.gz"))
        require(len(sdists) == 1, "release_sdist_count_invalid")
        normalize_sdist(sdists[0], source_date_epoch=int(source_date_epoch))


def normalize_sdist(path: Path, *, source_date_epoch: int) -> None:
    entries: list[tuple[tarfile.TarInfo, bytes | None]] = []
    with tarfile.open(path, "r:gz") as source:
        for member in sorted(source.getmembers(), key=lambda item: item.name):
            require(member.isfile() or member.isdir(), "release_sdist_link_forbidden")
            data = source.extractfile(member).read() if member.isfile() else None
            member.mtime, member.uid, member.gid = source_date_epoch, 0, 0
            member.uname, member.gname, member.pax_headers = "", "", {}
            member.mode = 0o644 if member.isfile() else 0o755
            entries.append((member, data))
    tmp = path.with_name(path.name + ".normalize")
    try:
        with tmp.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=source_date_epoch) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for member, data in entries:
                tar.addfile(member, io.BytesIO(data) if data is not None else None)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def tree_digest(root: Path, *, repo_root: Path | None = None, tracked_files: set[str] | None = None) -> str:
    base = repo_root or root.parent
    payload = [(p.relative_to(root).as_posix(), digest(p)) for p in _archive_files([root], base, tracked_files=tracked_files)]
    return hashlib.sha256(canonical(payload)).hexdigest()


def inspect_portable(*, portable: Path, source_manifest: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        extracted = Path(temporary) / "portable"
        extracted.mkdir()
        with zipfile.ZipFile(portable) as archive:
            names = archive.namelist()
            require(len(names) == len(set(names)), "release_portable_duplicate")
            for name in names:
                rel = Path(name)
                require(not rel.is_absolute() and ".." not in rel.parts, "release_portable_path_invalid")
            required = {
                "package.json",
                ".claude-plugin/marketplace.json",
                ".agents/plugins/marketplace.json",
                "plugins/agent-memory-sidecar/.codex-plugin/plugin.json",
                "plugins/agent-memory-sidecar/.claude-plugin/plugin.json",
                "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/SKILL.md",
                "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py",
                "skills/lly-memory/SKILL.md",
                "skills/lly-memory/agents/openai.yaml",
                "source-manifest.json",
                "plugins/agent-memory-sidecar/source-manifest.json",
                "specs/public-authority-cutover-v1.md",
                "COMPATIBILITY.md",
                "LICENSE",
            }
            require(required.issubset(names), "release_portable_content_missing")
            require(
                json.loads(archive.read("source-manifest.json")) == source_manifest
                and json.loads(archive.read("plugins/agent-memory-sidecar/source-manifest.json")) == source_manifest,
                "release_portable_manifest_mismatch",
            )
            archive.extractall(extracted)
        marketplace = json.loads((extracted / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        src = marketplace["plugins"][0]["source"]
        require(
            src["url"].rstrip("/").casefold() == source_manifest["sidecar"]["remote"].rstrip("/").casefold()
            and src["ref"] == source_manifest["sidecar"]["ref"],
            "release_marketplace_source_mismatch",
        )
        run([sys.executable, "-B", str(extracted / "plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py"), "--help"], cwd=extracted)


def _spdx_package(*, name: str, spdx_id: str, version: str, checksum: str, repository_url: str, commit: str, license_expression: str) -> dict[str, Any]:
    return {
        "name": name,
        "SPDXID": spdx_id,
        "versionInfo": version,
        "downloadLocation": f"{repository_url}/tree/{commit}",
        "filesAnalyzed": False,
        "checksums": [{"algorithm": "SHA256", "checksumValue": checksum}],
        "licenseConcluded": license_expression,
        "licenseDeclared": license_expression,
        "copyrightText": "NOASSERTION",
    }


def build(*, output: Path, repository_url: str, source_ref: str, root: Path = ROOT) -> dict[str, Any]:
    require(not output.exists(), "release_output_exists")
    require(GITHUB_REPOSITORY.fullmatch(repository_url.rstrip("/")) is not None, "release_repository_url_invalid")
    require(SAFE_REF.fullmatch(source_ref) is not None and ".." not in source_ref and "//" not in source_ref and "@{" not in source_ref, "release_source_ref_invalid")
    commit, versions = validate_release_source(repository_url=repository_url.rstrip("/"), source_ref=source_ref, root=root)
    authority = resolve_release_authority(root=root, repository_url=repository_url.rstrip("/"), source_ref=source_ref, commit=commit)
    source_date_epoch = git(["show", "-s", "--format=%ct", commit], root=root)
    output.mkdir(parents=True)
    try:
        run([sys.executable, "-B", "scripts/check_doc_links.py"], cwd=root)
        core_dir = output / "core"
        core_dir.mkdir()
        build_core_archives(root=root, output=core_dir, source_date_epoch=source_date_epoch)
        wheels, sdists = sorted(core_dir.glob("*.whl")), sorted(core_dir.glob("*.tar.gz"))
        require(len(wheels) == 1 and len(sdists) == 1, "release_core_artifact_count_invalid")
        wheel, sdist = wheels[0], sdists[0]
        inspect_core_archives(wheel, sdist, versions["core"])
        smoke_install(wheel)
        smoke_install_sdist(sdist)
        with tempfile.TemporaryDirectory() as temporary:
            repeat_dir = Path(temporary) / "repeat"
            repeat_dir.mkdir()
            build_core_archives(root=root, output=repeat_dir, source_date_epoch=source_date_epoch)
            repeated = sorted(repeat_dir.iterdir(), key=lambda i: i.name)
            original = sorted(core_dir.iterdir(), key=lambda i: i.name)
            require(
                [i.name for i in repeated] == [i.name for i in original]
                and [digest(i) for i in repeated] == [digest(i) for i in original],
                "release_core_not_reproducible",
            )
        source_manifest = {
            "contract_version": SOURCE_CONTRACT,
            "distribution": "release",
            "sidecar": {"remote": repository_url.rstrip("/") + ".git", "ref": source_ref, "commit": commit},
            "canonical_owner": None,
        }
        tracked_files = set(git(["ls-files"], root=root).splitlines())
        portable = output / f"agent-memory-portable-{versions['core']}.zip"
        deterministic_zip(
            output=portable,
            root=root,
            files=[
                root / "package.json",
                root / ".claude-plugin" / "marketplace.json",
                root / ".agents" / "plugins" / "marketplace.json",
                root / "plugins" / "agent-memory-sidecar",
                root / "skills" / "lly-memory",
                root / "docs" / "specs",
                root / "specs" / "agent-memory-core-v1.md",
                root / "specs" / "global-instruction-sync-v1.md",
                root / "specs" / "public-distribution-v1.md",
                root / "specs" / "public-authority-cutover-v1.md",
                root / "COMPATIBILITY.md",
                root / "LICENSE",
            ],
            generated={
                "source-manifest.json": canonical(source_manifest) + b"\n",
                "plugins/agent-memory-sidecar/source-manifest.json": canonical(source_manifest) + b"\n",
                f"core/{wheel.name}": wheel.read_bytes(),
                f"core/{sdist.name}": sdist.read_bytes(),
            },
            tracked_files=tracked_files,
        )
        inspect_portable(portable=portable, source_manifest=source_manifest)

        license_expression = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["license"]
        repo = repository_url.rstrip("/")
        created = datetime.fromtimestamp(int(source_date_epoch), tz=timezone.utc).isoformat().replace("+00:00", "Z")
        sbom = {
            "spdxVersion": "SPDX-2.3",
            "dataLicense": "CC0-1.0",
            "SPDXID": "SPDXRef-DOCUMENT",
            "name": f"agent-memory-sidecar-{versions['core']}",
            "documentNamespace": f"{repo}/releases/{source_ref}/{commit}/sbom",
            "creationInfo": {"created": created, "creators": ["Tool: agent-memory-release-builder"]},
            "packages": [
                _spdx_package(name="agent-memory-portable", spdx_id="SPDXRef-Package-Portable", version=versions["core"], checksum=digest(portable), repository_url=repo, commit=commit, license_expression=license_expression),
                _spdx_package(name="agent-memory-sidecar", spdx_id="SPDXRef-Package-Core", version=versions["core"], checksum=digest(wheel), repository_url=repo, commit=commit, license_expression=license_expression),
                _spdx_package(name="agent-memory-plugin", spdx_id="SPDXRef-Package-Plugin", version=versions["plugin"], checksum=tree_digest(root / "plugins/agent-memory-sidecar", repo_root=root, tracked_files=tracked_files), repository_url=repo, commit=commit, license_expression=license_expression),
            ],
            "relationships": [
                {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": "SPDXRef-Package-Portable"},
                {"spdxElementId": "SPDXRef-Package-Portable", "relationshipType": "CONTAINS", "relatedSpdxElement": "SPDXRef-Package-Core"},
                {"spdxElementId": "SPDXRef-Package-Portable", "relationshipType": "CONTAINS", "relatedSpdxElement": "SPDXRef-Package-Plugin"},
            ],
        }
        sbom_path = output / "agent-memory-sidecar.spdx.json"
        sbom_path.write_bytes(canonical(sbom) + b"\n")
        source_manifest_path = output / "source-manifest.json"
        source_manifest_path.write_bytes(canonical(source_manifest) + b"\n")

        artifact_paths = [wheel, sdist, portable, sbom_path, source_manifest_path]
        artifacts = [
            {"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
            for p in sorted(artifact_paths, key=lambda i: i.relative_to(output).as_posix())
        ]
        manifest = {
            "contract_version": CONTRACT,
            "status": "public_artifact_verified",
            "source": {
                "repository": repo,
                "ref": source_ref,
                "commit": commit,
                "authority_epoch": authority["authority_epoch"],
                "engineering_source_commit": authority["engineering_source_commit"],
                "initial_public_release": authority["initial_public_release"],
                "authority_activated_at": authority["activated_at"],
            },
            "versions": versions,
            "artifacts": artifacts,
            "verification": {
                "core_archive_inspected": True,
                "wheel_clean_install": True,
                "sdist_clean_install": True,
                "core_reproducible_rebuild": True,
                "portable_archive_inspected": True,
                "source_manifest_validated": True,
                "engineering_authority_verified": True,
                "document_links": True,
            },
        }
        manifest_path = output / "release-manifest.json"
        manifest_path.write_bytes(canonical(manifest) + b"\n")
        checksum_paths = [*artifact_paths, manifest_path]
        (output / "SHA256SUMS").write_text(
            "".join(f"{digest(p)}  {p.relative_to(output).as_posix()}\n" for p in checksum_paths),
            encoding="utf-8",
            newline="\n",
        )
        return manifest
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--source-ref", required=True)
    args = parser.parse_args()
    try:
        manifest = build(output=Path(args.output).expanduser().resolve(), repository_url=args.repository_url, source_ref=args.source_ref)
        print(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (ReleaseError, OSError, UnicodeError, json.JSONDecodeError, KeyError) as exc:
        print(json.dumps({"contract_version": CONTRACT, "status": "public_export_blocked", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

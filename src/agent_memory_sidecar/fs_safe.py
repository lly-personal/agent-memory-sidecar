"""Minimal same-UID filesystem safety, locking, secret redaction, and host path defaults."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any, Iterator

from agent_memory_sidecar.errors import CoreError

STATE_FILE_NAME = "instruction-sync.json"
LOCK_FILE_NAME = "agent-memory.lock"

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{2,}\.[A-Za-z0-9_-]{2,}\.[A-Za-z0-9_-]{10,}\b")),
    ("url_credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s/@]+@[^\s]+")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("kv_secret", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|password)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{12,}['\"]?")),
)


def logical_abs(path: Path | str) -> Path:
    """Return an absolute path without resolving symlinks on the target leaf."""
    return Path(os.path.abspath(Path(path).expanduser()))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_symlink_or_reparse(path: Path) -> bool:
    try:
        st = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def ensure_safe_file_target(path: Path, *, boundary: Path | None = None) -> None:
    """Reject symlinks/reparse points on the target and managed subpaths under boundary."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        st = None
    except NotADirectoryError as exc:
        raise CoreError("unsafe_target_path", f"Non-directory ancestor in target path: {path}") from exc
    if st is not None:
        if stat.S_ISLNK(st.st_mode) or bool(
            getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise CoreError("unsafe_target_path", f"Refusing symlink or reparse target: {path}")
        if not stat.S_ISREG(st.st_mode):
            raise CoreError("unsafe_target_path", f"Target is not a regular file: {path}")
    if boundary is not None:
        base_logical = logical_abs(boundary)
        base_resolved = boundary.resolve()
        cur = logical_abs(path).parent
        # Check is_symlink_or_reparse BEFORE stopping on cur.resolve() == base_resolved so loops linking back to boundary cannot bypass!
        for _ in range(64):
            if cur == base_logical:
                break
            if is_symlink_or_reparse(cur):
                raise CoreError("unsafe_target_path", f"Refusing symlink directory in target path: {cur}")
            try:
                if cur.resolve() == base_resolved:
                    break
            except OSError:
                pass
            if cur == cur.parent:
                break
            cur = cur.parent


def ensure_dir_inherit_acl(path: Path) -> None:
    """Create directories via os.mkdir() to preserve inherited parent ACLs (including Windows CodexSandboxUsers)."""
    if is_symlink_or_reparse(path):
        raise CoreError("unsafe_target_path", f"Refusing symlink directory: {path}")
    if path.exists():
        if not path.is_dir():
            raise CoreError("unsafe_target_path", f"Expected directory, found non-directory: {path}")
        return
    missing: list[Path] = []
    cur = path
    while not cur.exists():
        if is_symlink_or_reparse(cur):
            raise CoreError("unsafe_target_path", f"Refusing symlink directory: {cur}")
        missing.append(cur)
        if cur == cur.parent:
            break
        cur = cur.parent
    if cur.exists() and not cur.is_dir():
        raise CoreError("unsafe_target_path", f"Expected directory, found non-directory: {cur}")
    for folder in reversed(missing):
        try:
            os.mkdir(folder)
        except FileExistsError:
            if is_symlink_or_reparse(folder) or not folder.is_dir():
                raise CoreError("unsafe_target_path", f"Refusing non-directory at {folder}") from None


def atomic_write_bytes(path: Path, data: bytes, *, boundary: Path | None = None) -> None:
    """Atomically write bytes via same-directory temp file + fsync + os.replace."""
    ensure_safe_file_target(path, boundary=boundary)
    ensure_dir_inherit_acl(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".am-{path.name}-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    atomic_write_bytes(path, encoded, boundary=path.parent)


def snapshot_files(paths: list[Path]) -> list[tuple[Path, bytes | None]]:
    """Capture pre-write bytes (or None if absent) for best-effort rollback on multi-file failure."""
    snaps: list[tuple[Path, bytes | None]] = []
    for p in paths:
        if p.exists() and not is_symlink_or_reparse(p):
            snaps.append((p, p.read_bytes()))
        else:
            snaps.append((p, None))
    return snaps


def rollback_files(snapshots: list[tuple[Path, bytes | None]], *, cause: Exception | None = None) -> None:
    """Restore snapshotted files after a partial multi-file error; surface any restoration failure explicitly."""
    failures: list[str] = []
    for p, prior in reversed(snapshots):
        try:
            if prior is None:
                if p.exists() and not is_symlink_or_reparse(p):
                    p.unlink()
            else:
                atomic_write_bytes(p, prior, boundary=p.parent)
        except Exception as exc:
            failures.append(f"{p}: {exc}")
    if failures:
        raise CoreError(
            "rollback_incomplete",
            f"Multi-file write failed ({cause}) and rollback could not restore: {'; '.join(failures)}",
            {"cause": str(cause), "rollback_failures": failures},
        ) from cause


def read_json_file(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    ensure_safe_file_target(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoreError("corrupt_state", f"Failed to read JSON state at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CoreError("corrupt_state", f"Expected JSON object in {path}")
    return data


@contextmanager
def exclusive_lock(state_dir: Path) -> Iterator[None]:
    """Single-file cross-platform exclusive lock for write operations."""
    ensure_dir_inherit_acl(state_dir)
    lock_path = state_dir / LOCK_FILE_NAME
    ensure_safe_file_target(lock_path, boundary=state_dir)
    fh = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"0")
                fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()


def detect_secret(text: str) -> str | None:
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return name
    return None


def redact_secrets(text: str) -> str:
    out = text
    for name, pattern in SECRET_PATTERNS:
        out = pattern.sub(f"[REDACTED:{name}]", out)
    return out


def default_state_dir(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser()
    env = os.environ.get("AGENT_MEMORY_STATE_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".agents" / "agent-memory"


def default_codex_home(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser()
    env = os.environ.get("CODEX_HOME")
    return Path(env).expanduser() if env else Path.home() / ".codex"


def default_pi_agent_dir(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser()
    env = os.environ.get("PI_CODING_AGENT_DIR")
    return Path(env).expanduser() if env else Path.home() / ".pi" / "agent"


def default_claude_home(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser()
    env = os.environ.get("CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_HOME")
    return Path(env).expanduser() if env else Path.home() / ".claude"


def default_antigravity_home(override: Path | None = None) -> Path | None:
    if override is not None:
        return override.expanduser()
    env = os.environ.get("GEMINI_HOME") or os.environ.get("ANTIGRAVITY_HOME")
    if env:
        return Path(env).expanduser()
    return None

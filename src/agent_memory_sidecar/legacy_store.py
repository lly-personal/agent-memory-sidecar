"""Read-only inspection of legacy v0.5–v2.0 SQLite stores during v3 migration."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .errors import CoreError
from .file_security import assert_physical_regular_file, logical_absolute

LEGACY_CORE_V1_TABLES = frozenset(
    {
        "core_schema",
        "prompt_events",
        "runtime_sessions",
        "proposal_tokens",
        "approval_consumptions",
        "runtime_installation",
        "global_instruction_binding",
    }
)


def _ro_uri(path: Path) -> str:
    resolved = str(logical_absolute(path)).replace("\\", "/")
    if not resolved.startswith("/"):
        resolved = "/" + resolved
    return "file:" + quote(resolved, safe="/:") + "?mode=ro"


def inspect_legacy_store(
    path: Path | str,
    *,
    error_code: str = "instruction_binding_unavailable",
) -> dict[str, Any] | None:
    """Read legacy Core v1 runtime_installation and global_instruction_binding read-only."""
    target = logical_absolute(path)
    st = assert_physical_regular_file(
        target,
        allow_missing=True,
        allow_missing_parent=True,
        unsafe_code="store_unsafe",
        unsafe_message="Legacy Store path must be one regular non-link file",
    )
    if st is None:
        return None
    try:
        conn = sqlite3.connect(_ro_uri(target), uri=True, timeout=2.0)
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if "unable to open" in msg or "permission" in msg or "access" in msg:
            raise CoreError("store_permission_denied", "Legacy Store cannot be read in restricted context", path=str(target)) from exc
        raise CoreError(error_code, "Legacy Store could not be opened", path=str(target)) from exc
    except sqlite3.Error as exc:
        raise CoreError(error_code, "Legacy Store could not be opened", path=str(target)) from exc

    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        tables = {
            str(row["name"])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if not LEGACY_CORE_V1_TABLES.issubset(tables):
            raise CoreError(
                "migration_required",
                "Legacy pre-Core-v1 Store detected; upgrade via immutable release v0.8.0 first before upgrading to v3.x",
                upgrade_bridge="v0.8.0",
                path=str(target),
            )
        if tables != LEGACY_CORE_V1_TABLES:
            raise CoreError(
                "unrecognized_legacy_store",
                "SQLite file contains unrecognized tables outside Core v1; leaving database untouched",
                path=str(target),
                extra_tables=sorted(tables - LEGACY_CORE_V1_TABLES),
            )
        cs_row = conn.execute("SELECT schema_version, schema_sha256 FROM core_schema WHERE singleton = 1").fetchone()
        if (
            cs_row is None
            or str(cs_row["schema_version"]) != "core_v1"
            or not isinstance(cs_row["schema_sha256"], str)
            or len(cs_row["schema_sha256"]) != 64
        ):
            raise CoreError(
                "unrecognized_legacy_store",
                "SQLite core_schema row does not match Core v1 identity; leaving database untouched",
                path=str(target),
            )
        gb_row = conn.execute("SELECT * FROM global_instruction_binding WHERE singleton = 1").fetchone()
        ri_row = conn.execute("SELECT * FROM runtime_installation WHERE singleton = 1").fetchone()
        binding: dict[str, Any] | None = None
        if gb_row is not None:
            raw_gb = dict(gb_row)
            binding = {
                "source_root": str(raw_gb["source_root"]),
                "source_commit": str(raw_gb["source_commit"]),
                "source_file_sha256": str(raw_gb["source_file_sha256"]).removeprefix("sha256:"),
                "target_file_sha256": str(raw_gb["target_file_sha256"]).removeprefix("sha256:"),
                "updated_at": str(raw_gb["updated_at"]),
            }
        runtime: dict[str, Any] | None = dict(ri_row) if ri_row is not None else None
        return {"path": str(target), "global_binding": binding, "runtime_installation": runtime}
    except CoreError:
        raise
    except sqlite3.Error as exc:
        raise CoreError(error_code, "Legacy Store metadata is unreadable or corrupt", path=str(target)) from exc
    finally:
        conn.close()


def read_legacy_global_binding(
    path: Path | str,
    *,
    error_code: str = "instruction_binding_unavailable",
) -> dict[str, Any] | None:
    info = inspect_legacy_store(path, error_code=error_code)
    return info["global_binding"] if info is not None else None

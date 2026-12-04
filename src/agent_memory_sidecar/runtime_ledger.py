from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .database import CoreDatabase
from .errors import CoreError
from .identity import ProjectIdentity


EVENT_RETENTION_DAYS = 7
SESSION_RETENTION_DAYS = 7
PRUNE_INTERVAL_HOURS = 1


@dataclass(frozen=True)
class PromptEvent:
    event_id: str
    source_session: str
    scope_key: str
    prompt_sha256: str
    prompt_bytes: int
    created_at: str


class RuntimeLedger:
    def __init__(self, db: CoreDatabase) -> None:
        self.db = db

    def capture_prompt(
        self,
        *,
        identity: ProjectIdentity,
        source_session: str,
        prompt: str,
        metadata: dict[str, Any],
        now: str | None = None,
    ) -> PromptEvent:
        session = _required(source_session, "source_session")
        timestamp = _timestamp(now)
        encoded = str(prompt).encode("utf-8", errors="replace")
        digest = hashlib.sha256(encoded).hexdigest()
        event_id = f"evt_{uuid.uuid4().hex[:12]}"
        envelope = json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(envelope.encode("utf-8")) > 4096:
            raise CoreError("event_envelope_oversize", "bounded runtime event metadata exceeds 4 KiB")
        with self.db.transaction():
            current = self.db.conn.execute(
                "SELECT scope_key, context_epoch FROM runtime_sessions WHERE source_session = ?",
                (session,),
            ).fetchone()
            if current is not None and str(current["scope_key"]) != identity.scope_key:
                raise CoreError("scope_mismatch", "runtime session was reused across project scopes")
            self.db.conn.execute(
                """
                INSERT INTO prompt_events (
                    event_id, source_session, scope_key, cwd, repo_root, branch,
                    prompt_sha256, prompt_bytes, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    session,
                    identity.scope_key,
                    identity.cwd,
                    identity.repo_root,
                    identity.branch,
                    digest,
                    len(encoded),
                    envelope,
                    timestamp,
                ),
            )
            if current is None:
                self.db.conn.execute(
                    """
                    INSERT INTO runtime_sessions (
                        source_session, scope_key, context_epoch,
                        last_prompt_event_id, last_seen_at
                    ) VALUES (?, ?, 0, ?, ?)
                    """,
                    (session, identity.scope_key, event_id, timestamp),
                )
            else:
                self.db.conn.execute(
                    "UPDATE runtime_sessions SET last_prompt_event_id = ?, last_seen_at = ? WHERE source_session = ?",
                    (event_id, timestamp, session),
                )
            self._prune(timestamp)
        return PromptEvent(
            event_id=event_id,
            source_session=session,
            scope_key=identity.scope_key,
            prompt_sha256=digest,
            prompt_bytes=len(encoded),
            created_at=timestamp,
        )

    def current_event(self, *, source_session: str) -> PromptEvent:
        row = self.db.conn.execute(
            """
            SELECT e.event_id, e.source_session, e.scope_key, e.prompt_sha256,
                   e.prompt_bytes, e.created_at
            FROM runtime_sessions s
            JOIN prompt_events e ON e.event_id = s.last_prompt_event_id
            WHERE s.source_session = ?
            """,
            (_required(source_session, "source_session"),),
        ).fetchone()
        if row is None:
            raise CoreError("approval_invalid", "current prompt event was not found for this session")
        return _event(row)

    def resolve_approval_event(
        self,
        *,
        approval_ref: str,
        identity: ProjectIdentity,
        now: str | None = None,
    ) -> PromptEvent:
        event_id = event_id_from_ref(approval_ref)
        row = self.db.conn.execute(
            """
            SELECT e.event_id, e.source_session, e.scope_key, e.prompt_sha256,
                   e.prompt_bytes, e.created_at, s.last_prompt_event_id
            FROM prompt_events e
            JOIN runtime_sessions s ON s.source_session = e.source_session
            WHERE e.event_id = ?
            """,
            (event_id,),
        ).fetchone()
        if row is None or str(row["last_prompt_event_id"] or "") != event_id:
            raise CoreError("approval_invalid", "approval ref is missing, expired, or not the current prompt")
        if _parse_timestamp(str(row["created_at"])) < (
            _parse_timestamp(_timestamp(now)) - timedelta(days=EVENT_RETENTION_DAYS)
        ):
            raise CoreError("approval_invalid", "approval ref is older than the runtime event retention window")
        if str(row["scope_key"]) != identity.scope_key:
            raise CoreError(
                "scope_mismatch",
                "approval ref belongs to a different primary project scope",
                expected_scope=identity.scope_key,
                actual_scope=str(row["scope_key"]),
            )
        return _event(row)

    def _prune(self, now: str) -> None:
        current = _parse_timestamp(now)
        row = self.db.conn.execute("SELECT last_pruned_at FROM core_schema WHERE singleton = 1").fetchone()
        if row is not None and _parse_timestamp(str(row["last_pruned_at"])) > current - timedelta(
            hours=PRUNE_INTERVAL_HOURS
        ):
            return
        event_cutoff = (current - timedelta(days=EVENT_RETENTION_DAYS)).isoformat(timespec="seconds")
        session_cutoff = (current - timedelta(days=SESSION_RETENTION_DAYS)).isoformat(timespec="seconds")
        self.db.conn.execute("DELETE FROM proposal_tokens WHERE expires_at <= ?", (now,))
        self.db.conn.execute("DELETE FROM runtime_sessions WHERE last_seen_at < ?", (session_cutoff,))
        self.db.conn.execute(
            """
            DELETE FROM prompt_events
            WHERE created_at < ?
              AND event_id NOT IN (SELECT source_event_id FROM proposal_tokens)
            """,
            (event_cutoff,),
        )
        self.db.conn.execute("UPDATE core_schema SET last_pruned_at = ? WHERE singleton = 1", (now,))


def event_id_from_ref(approval_ref: str) -> str:
    value = str(approval_ref or "").strip()
    prefix = "user_prompt:"
    if not value.startswith(prefix):
        raise CoreError("approval_invalid", "approval ref must be an opaque user_prompt event reference")
    event_id = value[len(prefix) :].strip()
    if not event_id or any(character.isspace() for character in event_id):
        raise CoreError("approval_invalid", "approval ref is malformed")
    return event_id


def _event(row: Any) -> PromptEvent:
    return PromptEvent(
        event_id=str(row["event_id"]),
        source_session=str(row["source_session"]),
        scope_key=str(row["scope_key"]),
        prompt_sha256=str(row["prompt_sha256"]),
        prompt_bytes=int(row["prompt_bytes"]),
        created_at=str(row["created_at"]),
    )


def _required(value: Any, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise CoreError("invalid_request", f"{name} is required")
    return text


def _timestamp(value: str | None = None) -> str:
    if value is None:
        return datetime.now(UTC).replace(microsecond=0).isoformat()
    return _parse_timestamp(value).isoformat(timespec="seconds")


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise CoreError("invalid_timestamp", "timestamp is invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(microsecond=0)

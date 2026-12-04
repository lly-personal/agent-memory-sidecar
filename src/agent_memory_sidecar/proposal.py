from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal

from .errors import CoreError


Scope = Literal["project", "global"]
InstructionTarget = Literal["project_agents", "global_agents"]

PROPOSAL_FIELDS = frozenset(
    {
        "trigger",
        "action",
        "skip_boundary",
        "scope",
        "why",
        "evidence",
        "instruction_target",
    }
)
TARGET_FOR_SCOPE: dict[str, InstructionTarget] = {
    "project": "project_agents",
    "global": "global_agents",
}
MAX_REASON_BYTES = 4096
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class RuleProposal:
    trigger: str
    action: str
    skip_boundary: str
    scope: Scope
    why: str
    evidence: str
    instruction_target: InstructionTarget

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "RuleProposal":
        if not isinstance(payload, dict):
            raise CoreError("invalid_proposal", "proposal must be a JSON object")
        missing = sorted(PROPOSAL_FIELDS - set(payload))
        extra = sorted(set(payload) - PROPOSAL_FIELDS)
        if missing or extra:
            raise CoreError(
                "invalid_proposal",
                "proposal must contain exactly the seven required fields",
                missing=missing,
                extra=extra,
            )
        scope = _scope(payload["scope"])
        target = _target(payload["instruction_target"])
        expected = TARGET_FOR_SCOPE[scope]
        if target != expected:
            raise CoreError(
                "invalid_proposal",
                "scope and instruction_target do not match",
                scope=scope,
                instruction_target=target,
                expected_instruction_target=expected,
            )
        return cls(
            trigger=_behavior_text(payload["trigger"], "trigger"),
            action=_behavior_text(payload["action"], "action"),
            skip_boundary=_behavior_text(payload["skip_boundary"], "skip_boundary"),
            scope=scope,
            why=_bounded_text(payload["why"], "why"),
            evidence=_bounded_text(payload["evidence"], "evidence"),
            instruction_target=target,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "trigger": self.trigger,
            "action": self.action,
            "skip_boundary": self.skip_boundary,
            "scope": self.scope,
            "why": self.why,
            "evidence": self.evidence,
            "instruction_target": self.instruction_target,
        }

    @property
    def canonical_json(self) -> str:
        return json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    @property
    def proposal_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json.encode("utf-8")).hexdigest()


def _scope(value: Any) -> Scope:
    text = str(value or "").strip().casefold()
    if text not in TARGET_FOR_SCOPE:
        raise CoreError("invalid_proposal", "scope must be project or global", scope=text)
    return text  # type: ignore[return-value]


def _target(value: Any) -> InstructionTarget:
    text = str(value or "").strip()
    if text not in {"project_agents", "global_agents"}:
        raise CoreError(
            "invalid_proposal",
            "instruction_target must be project_agents or global_agents",
            instruction_target=text,
        )
    return text  # type: ignore[return-value]


def _behavior_text(value: Any, name: str) -> str:
    text = _normalized_text(value, name)
    if "\n" in text or "\r" in text:
        raise CoreError("invalid_proposal", f"{name} must be a single line", field=name)
    return text


def _bounded_text(value: Any, name: str) -> str:
    text = _normalized_text(value, name)
    if len(text.encode("utf-8")) > MAX_REASON_BYTES:
        raise CoreError(
            "invalid_proposal",
            f"{name} exceeds the {MAX_REASON_BYTES}-byte proposal budget",
            field=name,
        )
    return text


def _normalized_text(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise CoreError("invalid_proposal", f"{name} must be a string", field=name)
    text = unicodedata.normalize("NFC", value).strip()
    if not text or _CONTROL.search(text):
        raise CoreError(
            "invalid_proposal",
            f"{name} must be non-empty and contain no control characters",
            field=name,
        )
    return text

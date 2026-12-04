from __future__ import annotations


MAX_INGRESS_ANCHOR_BYTES = 48
INGRESS_ANCHOR_TEMPLATE = "approval_ref=user_prompt:{event_id}"

# Concise compatibility aliases for internal hook/test imports.
MAX_AMBIENT_CAPABILITY_BYTES = MAX_INGRESS_ANCHOR_BYTES


def build_ingress_anchor(event_id: str) -> str:
    safe_event_id = str(event_id).strip()
    if not safe_event_id or any(character.isspace() for character in safe_event_id):
        raise ValueError("ingress anchor event_id must be non-empty and contain no whitespace")
    anchor = INGRESS_ANCHOR_TEMPLATE.replace("{event_id}", safe_event_id, 1)
    if len(anchor.encode("utf-8")) > MAX_INGRESS_ANCHOR_BYTES:
        raise ValueError(f"ingress anchor exceeds {MAX_INGRESS_ANCHOR_BYTES} bytes")
    return anchor


build_ambient_capability = build_ingress_anchor

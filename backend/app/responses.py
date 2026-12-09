"""Standard AALAI response envelope helpers."""
from __future__ import annotations

from typing import Any, Optional


def ok(data: Any, audit_ref: Optional[str] = None, session_id: Optional[str] = None) -> dict[str, Any]:
    """Wrap a successful payload in the standard envelope."""
    body: dict[str, Any] = {"status": "success", "data": data}
    if audit_ref:
        body["audit_ref"] = audit_ref
    if session_id:
        body["session_id"] = session_id
    return body

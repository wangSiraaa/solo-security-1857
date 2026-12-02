"""Acceptance entry point: an artifact counts only if really issued and the
signer identity is confirmed under a registered sealing material.

The three headline acceptance events (five window changes, the
ratification deed, the closed-round reopen) each pass through
:func:`accept_envelope`; the events are allowed to use different materials,
and every call returns a machine-checkable report.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from .seals import ConfirmedIdentity, SealError, SealRegistry, SealedEnvelope


@dataclass
class Acceptance:
    ok: bool
    artifact_kind: str
    artifact_id: str
    report: Dict[str, Any]
    error: Optional[str] = None

    def __bool__(self) -> bool:
        return self.ok


def accept_envelope(
    registry: SealRegistry,
    envelope: SealedEnvelope,
    *,
    expected_issuer: Optional[str] = None,
) -> Acceptance:
    """Verify an issued envelope and confirm its identity binding."""
    try:
        confirmed: ConfirmedIdentity = registry.verify(envelope)
        if expected_issuer is not None and confirmed.issuer_id != expected_issuer:
            return Acceptance(
                False, envelope.kind, envelope.artifact_id,
                {"issued": True, "identity_confirmed": False},
                error=f"issuer {confirmed.issuer_id!r} != expected {expected_issuer!r}",
            )
        return Acceptance(
            True, envelope.kind, envelope.artifact_id,
            {"issued": True, **confirmed.as_dict()},
        )
    except SealError as exc:
        return Acceptance(
            False, envelope.kind, envelope.artifact_id,
            {"issued": True, "identity_confirmed": False},
            error=str(exc),
        )


def accept_dict(registry: SealRegistry, d: dict, *, expected_issuer: Optional[str] = None) -> Acceptance:
    return accept_envelope(registry, _env_from_dict(d), expected_issuer=expected_issuer)


def _env_from_dict(d: dict) -> SealedEnvelope:
    return SealedEnvelope(
        kind=d["kind"], artifact_id=d["artifact_id"], issuer_id=d["issuer_id"],
        material_id=d["material_id"], issued_at=d["issued_at"], payload=d["payload"],
        tag=d["tag"], nonce=d.get("nonce", ""),
    )

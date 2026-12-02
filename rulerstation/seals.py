"""Sealing materials and actually-issued, identity-confirmed envelopes.

The ruler-station story lives in the same fictional world as
``probestation`` and reuses its HMAC-SHA256 canonical encoding.  The new
twist is that the acceptance rules explicitly allow *different sealing
materials* for the different issued events:

* the calibration office's chart seal (留一极端图出证),
* the dispatch desk's window-change / plan seal (改窗通知、领定案),
* the ratification board's deed seal (追认书),
* the archive keeper's reopen seal (重开令),
* and, on route B, the testimony seal used for named range verdicts.

An artifact is accepted only when its tag verifies under the material bound
to the stated issuer identity ("实发和确证身份").  Old certificates are
re-checked with the material *snapshot captured at their own issuance time*
("旧出证各用当时材料重验"), never with a rotated current key.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from probestation.crypto import mac, verify_mac


class SealError(Exception):
    """Raised when an envelope cannot be authenticated or is mis-bound."""


def now_iso() -> str:
    """Deterministic-ish current timestamp (scenarios pass explicit dates)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class SealMaterial:
    """A local stand-in for a physical sealing material + its signing key.

    ``kind`` is the human meaning (wax seal / lead seal / tamper tape / ...);
    ``holder_id`` is the confirmed identity the material is bound to.  The
    key is fictional and never leaves the simulation.
    """

    material_id: str
    kind: str
    holder_id: str
    key: bytes
    label: str = ""

    def public_dict(self) -> dict:
        return {
            "material_id": self.material_id,
            "kind": self.kind,
            "holder_id": self.holder_id,
            "label": self.label,
        }


@dataclass(frozen=True)
class ConfirmedIdentity:
    """Result of accepting an envelope: the issuer identity is confirmed."""

    issuer_id: str
    material_id: str
    material_kind: str
    tag_valid: bool = True

    def as_dict(self) -> dict:
        return {
            "identity_confirmed": True,
            "issuer_id": self.issuer_id,
            "material_id": self.material_id,
            "material_kind": self.material_kind,
            "tag_valid": self.tag_valid,
        }


@dataclass(frozen=True)
class SealedEnvelope:
    """A signed, actually-issued artifact envelope.

    The tag covers the whole signed body (kind/id/issuer/material/time and
    the canonical payload), so any payload or binding change invalidates it.
    """

    kind: str
    artifact_id: str
    issuer_id: str
    material_id: str
    issued_at: str
    payload: Dict[str, Any]
    tag: str
    nonce: str = ""

    def signed_body(self) -> dict:
        return {
            "kind": self.kind,
            "artifact_id": self.artifact_id,
            "issuer_id": self.issuer_id,
            "material_id": self.material_id,
            "issued_at": self.issued_at,
            "nonce": self.nonce,
            "payload": self.payload,
        }

    def as_dict(self) -> dict:
        d = self.signed_body()
        d["tag"] = self.tag
        return d


@dataclass
class IssuanceRecord:
    """Append-only ledger row: the envelope plus its *then* material snapshot."""

    seq: int
    envelope: SealedEnvelope
    material_snapshot: SealMaterial

    def reverify(self) -> ConfirmedIdentity:
        """Re-verify this old issuance with the material it was sealed with."""
        return SealRegistry()._verify_with(self.envelope, self.material_snapshot)  # noqa: SLF001

    def acceptance(self) -> dict:
        conf = self.reverify()
        return {
            "artifact_kind": self.envelope.kind,
            "artifact_id": self.envelope.artifact_id,
            "issued": True,
            **conf.as_dict(),
        }


class SealRegistry:
    """Registers sealing materials and issues/verifies envelopes."""

    def __init__(self) -> None:
        self._materials: Dict[str, SealMaterial] = {}

    # -- material book ------------------------------------------------------
    def register(self, material: SealMaterial) -> SealMaterial:
        existing = self._materials.get(material.material_id)
        if existing is not None:
            if existing.holder_id != material.holder_id or existing.key != material.key:
                raise SealError(f"material {material.material_id!r} re-registered with different identity/key")
            return existing
        self._materials[material.material_id] = material
        return material

    def get(self, material_id: str) -> SealMaterial:
        try:
            return self._materials[material_id]
        except KeyError as exc:
            raise SealError(f"unknown sealing material {material_id!r}") from exc

    def material_ids(self) -> List[str]:
        return sorted(self._materials)

    # -- issuance -----------------------------------------------------------
    def issue(
        self,
        *,
        kind: str,
        artifact_id: str,
        issuer_id: str,
        material_id: str,
        payload: Dict[str, Any],
        issued_at: Optional[str] = None,
        nonce: Optional[str] = None,
    ) -> SealedEnvelope:
        mat = self.get(material_id)
        if issuer_id != mat.holder_id:
            raise SealError(
                f"issuer {issuer_id!r} is not the holder of material {material_id!r} "
                f"(holder {mat.holder_id!r})"
            )
        env = SealedEnvelope(
            kind=kind,
            artifact_id=artifact_id,
            issuer_id=issuer_id,
            material_id=material_id,
            issued_at=issued_at or now_iso(),
            payload=dict(payload),
            tag="",
            nonce=nonce or secrets.token_hex(8),
        )
        tag = mac(mat.key, env.signed_body())
        return replace(env, tag=tag)

    # -- verification --------------------------------------------------------
    @staticmethod
    def _verify_with(env: SealedEnvelope, mat: SealMaterial) -> ConfirmedIdentity:
        if env.issuer_id != mat.holder_id:
            raise SealError(
                f"envelope issuer {env.issuer_id!r} does not match material holder {mat.holder_id!r}"
            )
        if not verify_mac(mat.key, env.signed_body(), env.tag):
            raise SealError(f"seal tag does not verify for {env.kind}/{env.artifact_id}")
        return ConfirmedIdentity(env.issuer_id, env.material_id, mat.kind)

    def verify(self, env: SealedEnvelope) -> ConfirmedIdentity:
        return self._verify_with(env, self.get(env.material_id))

    def verify_dict(self, d: dict) -> ConfirmedIdentity:
        """Verify an envelope handed over as plain JSON-able dict."""
        env = SealedEnvelope(
            kind=d["kind"],
            artifact_id=d["artifact_id"],
            issuer_id=d["issuer_id"],
            material_id=d["material_id"],
            issued_at=d["issued_at"],
            payload=d["payload"],
            tag=d["tag"],
            nonce=d.get("nonce", ""),
        )
        return self.verify(env)


class IssuanceLedger:
    """The "actually issued" book: every sealed artifact is recorded once."""

    def __init__(self) -> None:
        self.records: List[IssuanceRecord] = []

    def append(self, envelope: SealedEnvelope, material: SealMaterial) -> IssuanceRecord:
        rec = IssuanceRecord(seq=len(self.records) + 1, envelope=envelope, material_snapshot=material)
        self.records.append(rec)
        return rec

    def add(self, registry: SealRegistry, envelope: SealedEnvelope) -> IssuanceRecord:
        return self.append(envelope, registry.get(envelope.material_id))

    def by_artifact(self, artifact_id: str) -> Optional[IssuanceRecord]:
        for rec in self.records:
            if rec.envelope.artifact_id == artifact_id:
                return rec
        return None

    def acceptance_report(self) -> List[dict]:
        return [rec.acceptance() for rec in self.records]

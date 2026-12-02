"""Process windows: the closed accepted-reading ranges the dispatcher alone owns.

A window is a **closed** interval ``[lo, hi]`` over leave-one-out means:
boundary equality is acceptance (the worked ``[4, 6]`` window accepts an
envelope whose endpoints are exactly ``4`` and ``6``).

Window revisions are issued as sealed ``WindowNotice`` envelopes by the
dispatch desk, so each of the five repeated changes is "actually issued and
identity-confirmed" and carries its own version history.  The calibration
chart never contains a window -- comparison is a pure offline step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Dict, List, Optional

from .readings import as_fraction, fmt_fraction, frac_pair
from .seals import IssuanceLedger, SealRegistry, SealedEnvelope


@dataclass(frozen=True)
class Window:
    """A closed accepted range for one process window."""

    window_id: str
    lo: Fraction
    hi: Fraction
    process_id: str = ""
    label: str = ""

    def __post_init__(self) -> None:
        if self.lo > self.hi:
            raise ValueError(f"window {self.window_id!r} has lo > hi")

    @classmethod
    def parse(cls, window_id: str, lo, hi, process_id: str = "", label: str = "") -> "Window":
        return cls(window_id, as_fraction(lo), as_fraction(hi), process_id, label)

    def text(self) -> str:
        return f"[{fmt_fraction(self.lo)}, {fmt_fraction(self.hi)}]"

    def contains(self, value: Fraction) -> bool:
        return self.lo <= value <= self.hi

    def as_dict(self) -> Dict[str, Any]:
        return {
            "window_id": self.window_id,
            "process_id": self.process_id,
            "label": self.label,
            "lo_num": self.lo.numerator,
            "lo_den": self.lo.denominator,
            "hi_num": self.hi.numerator,
            "hi_den": self.hi.denominator,
            "range_text": self.text(),
            "closed": True,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Window":
        return cls(
            d["window_id"],
            Fraction(d["lo_num"], d["lo_den"]),
            Fraction(d["hi_num"], d["hi_den"]),
            d.get("process_id", ""),
            d.get("label", ""),
        )


@dataclass
class WindowNotice:
    """One sealed revision of a process window."""

    notice_id: str
    version: int
    window: Window
    changed_at: str
    reason: str
    envelope: Optional[SealedEnvelope] = None

    def acceptance(self, registry: SealRegistry) -> dict:
        assert self.envelope is not None
        conf = registry.verify(self.envelope)
        return {
            "notice_id": self.notice_id,
            "version": self.version,
            "window": self.window.text(),
            "issued": True,
            **conf.as_dict(),
        }


class WindowChangeBook:
    """Versioned, sealed window-change history for one process."""

    def __init__(
        self,
        process_id: str,
        registry: SealRegistry,
        ledger: Optional[IssuanceLedger] = None,
        issuer_id: str = "DISPATCH-DESK",
    ) -> None:
        self.process_id = process_id
        self.registry = registry
        self.ledger = ledger or IssuanceLedger()
        self.issuer_id = issuer_id
        self.notices: List[WindowNotice] = []

    @property
    def current(self) -> Window:
        if not self.notices:
            raise KeyError(f"no window issued for process {self.process_id!r}")
        return self.notices[-1].window

    def revise(
        self,
        *,
        lo,
        hi,
        changed_at: str,
        reason: str,
        material_id: str,
        notice_id: Optional[str] = None,
        window_id: Optional[str] = None,
        label: str = "",
    ) -> WindowNotice:
        version = len(self.notices) + 1
        wid = window_id or f"{self.process_id}-W"
        nid = notice_id or f"WIN-{self.process_id}-V{version:02d}"
        window = Window.parse(wid, lo, hi, self.process_id, label or f"第{version}版窗")
        payload = {
            "kind": "window_change",
            "process_id": self.process_id,
            "version": version,
            "window": window.as_dict(),
            "changed_at": changed_at,
            "reason": reason,
        }
        env = self.registry.issue(
            kind="window_notice",
            artifact_id=nid,
            issuer_id=self.issuer_id,
            material_id=material_id,
            payload=payload,
            issued_at=changed_at,
        )
        self.ledger.add(self.registry, env)
        notice = WindowNotice(nid, version, window, changed_at, reason, env)
        self.notices.append(notice)
        return notice

    def acceptance_report(self) -> List[dict]:
        return [n.acceptance(self.registry) for n in self.notices]

"""Route B: customer inquiries and named range-only testimonies.

Instead of handing the workshop the full ordered retest and LOO chart, the
customer asks the calibration office about several rulers under *different
accepted ranges*.  The office answers each ruler with a **named testimony**
whose payload contains only the verdict against the queried closed window:

* ``within_verified_range`` -- the ruler's verified LOO envelope is inside
  the queried range ("已核范围内");
* ``outside_range`` -- it is not ("区外").

No readings, means, or endpoint exclusions leave the office, so retest
detail is protected.  Because the window is bound inside the sealed
testimony, a temporary window change is a *new inquiry*; an old order is
checked against the testimony signed at its own time (the ledger snapshot
material).  The dispatch desk runs the appointment book.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .windows import Window

VERDICT_WITHIN = "within_verified_range"
VERDICT_OUTSIDE = "outside_range"

VERDICT_ZH = {
    VERDICT_WITHIN: "已核范围内",
    VERDICT_OUTSIDE: "区外",
}


@dataclass(frozen=True)
class InquiryItem:
    """One ruler queried against one specific closed window."""

    request_id: str
    ruler_id: str
    window: Window


@dataclass
class Inquiry:
    inquiry_id: str
    customer_id: str
    created_at: str
    items: List[InquiryItem] = field(default_factory=list)
    appointment_id: Optional[str] = None

    def rulers(self) -> List[str]:
        return [it.ruler_id for it in self.items]


@dataclass
class Appointment:
    appointment_id: str
    customer_id: str
    slot: str  # e.g. "2026-12-01T10:00+08:00"
    inquiry_id: Optional[str] = None
    status: str = "booked"  # booked | held | done | cancelled
    note: str = ""


class AppointmentBook:
    """The dispatch desk's appointment ledger for route B."""

    def __init__(self) -> None:
        self.appointments: Dict[str, Appointment] = {}

    def book(
        self,
        appointment_id: str,
        customer_id: str,
        slot: str,
        note: str = "",
    ) -> Appointment:
        if appointment_id in self.appointments:
            raise ValueError(f"appointment {appointment_id!r} already booked")
        appt = Appointment(appointment_id, customer_id, slot, note=note)
        self.appointments[appointment_id] = appt
        return appt

    def attach_inquiry(self, appointment_id: str, inquiry_id: str) -> Appointment:
        appt = self.appointments[appointment_id]
        appt.inquiry_id = inquiry_id
        appt.status = "held"
        return appt

    def mark_done(self, appointment_id: str) -> Appointment:
        self.appointments[appointment_id].status = "done"
        return self.appointments[appointment_id]


@dataclass
class Testimony:
    """A single named range verdict (the only measurement information released)."""

    testimony_id: str
    inquiry_id: str
    customer_id: str
    ruler_id: str
    issuer_id: str
    window: Window
    verdict: str
    backed_identity_id: str
    issued_at: str
    envelope: object = None  # SealedEnvelope, attached by the office

    def verdict_zh(self) -> str:
        return VERDICT_ZH[self.verdict]

    def public_payload(self) -> dict:
        """Exactly what the customer may receive: no retest detail."""
        return {
            "kind": "named_testimony",
            "testimony_id": self.testimony_id,
            "inquiry_id": self.inquiry_id,
            "customer_id": self.customer_id,
            "ruler_id": self.ruler_id,
            "issuer_id": self.issuer_id,
            "window": self.window.as_dict(),
            "verdict": self.verdict,
            "verdict_zh": self.verdict_zh(),
            "backed_by_identity": self.backed_identity_id,
            "issued_at": self.issued_at,
        }

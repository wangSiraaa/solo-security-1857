"""Ruler leave-one-out certification and dispatch station (local simulation).

A stdlib-only companion to ``probestation``.  It implements the ruler story:

* ``readings`` / ``loo`` -- unique verifiable actual records, duplicate-import
  suppression, the >=3 round gate, and exact leave-one-out min/max means with
  the excluded 实录 attribution plus a re-checkable extreme chart.
* ``windows`` -- sealed, versioned closed process windows (the dispatcher's
  repeated changes).
* ``seals`` -- several sealing materials / identities, issued envelopes and
  an issuance ledger with then-material re-verification.
* ``office`` / ``inquiry`` -- route A direct charts and route B range-only
  named testimonies + appointment book; ratification/new-identity re-issue
  and closed-round reopen.
* ``dispatch`` -- the dispatcher's locks / expiry / windows, maximum-cardinality
  matching with earliest-start priority and numbered feasible plans, plus
  traceable deferral diagnostics.
* ``scenarios`` -- the worked answer sheets (尺甲 [4,4,8] etc.).

All keys, seals and devices are fictional HMAC stand-ins; no real hardware.
"""

from __future__ import annotations

from .dispatch import (
    Assignment,
    Deferral,
    Dispatcher,
    DispatchResult,
    EdgeStatus,
    IssueOutcome,
    Lock,
    Plan,
    RulerProfile,
    WorkOrder,
    maximum_matching_cardinality,
)
from .inquiry import (
    Appointment,
    AppointmentBook,
    Inquiry,
    InquiryItem,
    Testimony,
    VERDICT_OUTSIDE,
    VERDICT_WITHIN,
    VERDICT_ZH,
)
from .loo import (
    FitVerdict,
    LooAnalysis,
    LooChart,
    check_chart_payload,
    compute_loo,
    chart_from_payload,
)
from .office import CalibrationOffice, ChartIssuance, TestimonyIssuance
from .readings import (
    MIN_READINGS_PER_ROUND,
    Reading,
    ReadingSeal,
    Round,
    RoundGateError,
    certified_readings,
    dedupe_readings,
    merge_imports,
)
from .seals import (
    ConfirmedIdentity,
    IssuanceLedger,
    IssuanceRecord,
    SealError,
    SealMaterial,
    SealRegistry,
    SealedEnvelope,
)
from .windows import Window, WindowChangeBook, WindowNotice
from . import scenarios

__all__ = [
    # seals / identity
    "SealMaterial", "SealRegistry", "SealedEnvelope", "ConfirmedIdentity",
    "IssuanceLedger", "IssuanceRecord", "SealError",
    # readings / LOO
    "Reading", "ReadingSeal", "Round", "RoundGateError",
    "MIN_READINGS_PER_ROUND", "certified_readings", "dedupe_readings",
    "merge_imports", "compute_loo", "LooAnalysis", "LooChart", "FitVerdict",
    "check_chart_payload", "chart_from_payload",
    # windows
    "Window", "WindowNotice", "WindowChangeBook",
    # dispatch
    "Dispatcher", "WorkOrder", "Lock", "RulerProfile", "EdgeStatus",
    "Plan", "Assignment", "Deferral", "DispatchResult", "IssueOutcome",
    "maximum_matching_cardinality",
    # office / route B
    "CalibrationOffice", "ChartIssuance", "TestimonyIssuance",
    "Inquiry", "InquiryItem", "Testimony", "Appointment", "AppointmentBook",
    "VERDICT_WITHIN", "VERDICT_OUTSIDE", "VERDICT_ZH",
    # scenarios
    "scenarios",
]

__version__ = "1.0.0"

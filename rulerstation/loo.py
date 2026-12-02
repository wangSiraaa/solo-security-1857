"""Leave-one-out extremes and the verifiable extreme chart (路线 A core).

For a round of ``n`` unique verifiable actual readings, delete exactly one
record at a time and average the remaining ``n-1``.  We keep:

* the attainable minimum mean and **which actual record(s)** its exclusion
  produced (the endpoint excludes that 实录),
* the attainable maximum mean and the same attribution,
* every leave-one-out mean so the whole chart is independently re-checkable.

All arithmetic is exact ``Fraction``.  A ruler is admissible for a *closed*
process window iff the **whole** extreme interval ``[min_mean, max_mean]``
lies inside the window -- this is the "one mis-registered reading gives
margin" rule: for ``[4, 4, 8]`` the extremes are ``4`` (drop the big ``8``)
and ``6`` (drop one of the ``4``s), exactly filling ``[4, 6]``; changing the
big record to ``10`` lifts the max to ``7`` and the ruler fails ``[4, 6]``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .readings import Reading, as_fraction, fmt_fraction, frac_pair
from .windows import Window

LOO_CHART_SCHEMA = "rulerstation.loo-chart/1"


class LooGateError(ValueError):
    """Leave-one-out cannot be computed for a round below the minimum size."""


@dataclass(frozen=True)
class LeaveOneOut:
    order: int
    excluded: Reading
    mean: Fraction

    def as_dict(self) -> dict:
        return {
            "order": self.order,
            "excluded_record_id": self.excluded.record_id,
            "excluded_source_id": self.excluded.source_id,
            "excluded_value_text": self.excluded.value_text(),
            "mean_num": self.mean.numerator,
            "mean_den": self.mean.denominator,
            "mean_text": fmt_fraction(self.mean),
        }


@dataclass(frozen=True)
class Endpoint:
    mean: Fraction
    excluded: Tuple[Reading, ...]

    @property
    def record_ids(self) -> Tuple[str, ...]:
        return tuple(r.record_id for r in self.excluded)

    def as_dict(self) -> dict:
        return {
            "mean_num": self.mean.numerator,
            "mean_den": self.mean.denominator,
            "mean_text": fmt_fraction(self.mean),
            "excluded": [
                {
                    "record_id": r.record_id,
                    "source_id": r.source_id,
                    "value_text": r.value_text(),
                }
                for r in self.excluded
            ],
            "excluded_record_ids": list(self.record_ids),
        }


@dataclass(frozen=True)
class FitVerdict:
    fits: bool
    status: str  # "within" | "below_lower" | "above_upper"
    window_text: str
    min_text: str
    max_text: str
    violations: Tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "fits": self.fits,
            "status": self.status,
            "window": self.window_text,
            "min_mean": self.min_text,
            "max_mean": self.max_text,
            "violations": list(self.violations),
        }


@dataclass
class LooAnalysis:
    ruler_id: str
    round_id: str
    n: int
    leaves: Tuple[LeaveOneOut, ...]
    min_endpoint: Endpoint
    max_endpoint: Endpoint

    @property
    def min_mean(self) -> Fraction:
        return self.min_endpoint.mean

    @property
    def max_mean(self) -> Fraction:
        return self.max_endpoint.mean

    def interval_text(self) -> str:
        return f"[{fmt_fraction(self.min_mean)}, {fmt_fraction(self.max_mean)}]"

    def evaluate(self, window: Window) -> FitVerdict:
        """Containment of the full LOO extreme interval in a closed window."""
        violations: List[str] = []
        if self.min_mean < window.lo:
            violations.append(
                f"min LOO mean {fmt_fraction(self.min_mean)} < window lower {window.text()}"
            )
        if self.max_mean > window.hi:
            violations.append(
                f"max LOO mean {fmt_fraction(self.max_mean)} > window upper {window.text()}"
            )
        if not violations:
            return FitVerdict(
                True, "within", window.text(),
                fmt_fraction(self.min_mean), fmt_fraction(self.max_mean), (),
            )
        status = "below_lower" if self.min_mean < window.lo else "above_upper"
        return FitVerdict(
            False, status, window.text(),
            fmt_fraction(self.min_mean), fmt_fraction(self.max_mean), tuple(violations),
        )

    def as_dict(self) -> dict:
        return {
            "ruler_id": self.ruler_id,
            "round_id": self.round_id,
            "n": self.n,
            "interval_text": self.interval_text(),
            "min_endpoint": self.min_endpoint.as_dict(),
            "max_endpoint": self.max_endpoint.as_dict(),
            "leave_outs": [leaf.as_dict() for leaf in self.leaves],
        }


def compute_loo(
    readings: Sequence[Reading],
    *,
    ruler_id: str = "",
    round_id: str = "",
    min_n: int = 3,
) -> LooAnalysis:
    """Delete exactly one record at a time and average the rest.

    ``readings`` should already be unique and verifiable (see
    ``readings.certified_readings``).  Ties at an endpoint keep *every*
    attaining excluded record, so "which 实录 the endpoint excludes" is
    never ambiguous.
    """
    ordered = sorted(readings, key=lambda r: (r.seq, r.record_id))
    n = len(ordered)
    if n < min_n:
        raise LooGateError(f"leave-one-out needs at least {min_n} readings, got {n}")
    total = sum((r.value for r in ordered), Fraction(0))
    leaves: List[LeaveOneOut] = []
    for order, r in enumerate(ordered, start=1):
        mean = (total - r.value) / (n - 1)
        leaves.append(LeaveOneOut(order=order, excluded=r, mean=mean))
    min_mean = min(leaf.mean for leaf in leaves)
    max_mean = max(leaf.mean for leaf in leaves)
    min_excluded = tuple(leaf.excluded for leaf in leaves if leaf.mean == min_mean)
    max_excluded = tuple(leaf.excluded for leaf in leaves if leaf.mean == max_mean)
    return LooAnalysis(
        ruler_id=ruler_id,
        round_id=round_id,
        n=n,
        leaves=tuple(leaves),
        min_endpoint=Endpoint(min_mean, min_excluded),
        max_endpoint=Endpoint(max_mean, max_excluded),
    )


# --------------------------------------------------------------------------
# The chart artifact (route A): ordered retest + checkable extremes
# --------------------------------------------------------------------------
@dataclass
class LooChart:
    """The calibration office's ordered retest + LOO extreme chart."""

    chart_id: str
    identity_id: str  # issuing identity (minted anew on every re-issue / redo)
    issuer_id: str
    ruler_id: str
    fixture_id: str
    round_id: str
    revision: str
    project_id: str
    project_control: Dict[str, Any]
    issued_at: str
    analysis: LooAnalysis
    seal_material_id: str = ""
    supersedes: Optional[str] = None
    excluded_unverifiable: Tuple[str, ...] = ()

    def payload(self) -> Dict[str, Any]:
        return {
            "schema": LOO_CHART_SCHEMA,
            "lead": "检定处·有序复测与留一极端图",
            "chart_id": self.chart_id,
            "identity_id": self.identity_id,
            "issuer_id": self.issuer_id,
            "seal_material_id": self.seal_material_id,
            "ruler_id": self.ruler_id,
            "fixture_id": self.fixture_id,
            "round_id": self.round_id,
            "revision": self.revision,
            "supersedes": self.supersedes,
            "project_id": self.project_id,
            "project_control": self.project_control,
            "issued_at": self.issued_at,
            "excluded_unverifiable": list(self.excluded_unverifiable),
            "readings": [leaf.excluded.as_dict() for leaf in self.analysis.leaves],
            "loo": self.analysis.as_dict(),
        }

    def evaluate(self, window: Window) -> FitVerdict:
        return self.analysis.evaluate(window)

    def as_dict(self) -> dict:
        return self.payload()


def chart_from_payload(payload: Dict[str, Any]) -> LooChart:
    """Rebuild a (unchecked) chart view from its canonical payload."""
    readings = [
        Reading(
            record_id=r["record_id"],
            value=Fraction(r["value_num"], r["value_den"]),
            source_id=r.get("source_id", r["record_id"]),
            seq=r.get("seq", 0),
            taken_at=r.get("taken_at", ""),
        )
        for r in payload["readings"]
    ]
    analysis = compute_loo(
        readings,
        ruler_id=payload["ruler_id"],
        round_id=payload["round_id"],
    )
    return LooChart(
        chart_id=payload["chart_id"],
        identity_id=payload["identity_id"],
        issuer_id=payload["issuer_id"],
        ruler_id=payload["ruler_id"],
        fixture_id=payload.get("fixture_id", ""),
        round_id=payload["round_id"],
        revision=payload.get("revision", ""),
        project_id=payload.get("project_id", ""),
        project_control=payload.get("project_control", {}),
        issued_at=payload["issued_at"],
        analysis=analysis,
        seal_material_id=payload.get("seal_material_id", ""),
        supersedes=payload.get("supersedes"),
    )


def check_chart_payload(payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Independently recompute the LOO extremes from the chart's ordered records.

    Returns ``(ok, mismatches)``.  This is the workshop-side "可校核" check:
    no trust in the stored endpoint numbers, only in the records.
    """
    problems: List[str] = []
    try:
        chart = chart_from_payload(payload)
    except Exception as exc:  # noqa: BLE001
        return False, [f"cannot rebuild chart: {exc}"]
    loo = payload.get("loo", {})
    if loo.get("n") != chart.analysis.n:
        problems.append(f"n mismatch: payload {loo.get('n')} vs recomputed {chart.analysis.n}")
    me = loo.get("min_endpoint", {})
    xe = loo.get("max_endpoint", {})
    if Fraction(me.get("mean_num", 0), me.get("mean_den", 1)) != chart.analysis.min_mean:
        problems.append("min endpoint mean does not recompute")
    if Fraction(xe.get("mean_num", 0), xe.get("mean_den", 1)) != chart.analysis.max_mean:
        problems.append("max endpoint mean does not recompute")
    payload_min_ids = tuple(me.get("excluded_record_ids", []))
    payload_max_ids = tuple(xe.get("excluded_record_ids", []))
    if set(payload_min_ids) != set(chart.analysis.min_endpoint.record_ids):
        problems.append(
            f"min exclusion attribution mismatch: {payload_min_ids} vs {chart.analysis.min_endpoint.record_ids}"
        )
    if set(payload_max_ids) != set(chart.analysis.max_endpoint.record_ids):
        problems.append(
            f"max exclusion attribution mismatch: {payload_max_ids} vs {chart.analysis.max_endpoint.record_ids}"
        )
    # Every leave-one-out row must recompute too.
    recomputed = {leaf.excluded.record_id: leaf.mean for leaf in chart.analysis.leaves}
    for row in loo.get("leave_outs", []):
        rid = row["excluded_record_id"]
        got = recomputed.get(rid)
        want = Fraction(row["mean_num"], row["mean_den"])
        if got != want:
            problems.append(f"leave-out mean mismatch for {rid}: {want} vs {got}")
    return (not problems), problems

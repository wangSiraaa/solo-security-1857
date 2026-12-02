"""The calibration office (检定处): issues charts and named testimonies.

It owns the signing registry / issuance ledger and the per-record reading
seal.  Two release modes share one verified LOO engine:

* :meth:`issue_chart` -- route A: an ordered retest + checkable LOO extreme
  chart, sealed under a chart material and minted under a fresh identity id
  on every issuance.  A ratified modification must come back here as a *new
  identity* (a new round revision / chart id with ``supersedes``); the old
  envelope and its then-material snapshot stay in the ledger and can be
  re-verified forever.
* :meth:`answer_inquiry` -- route B: for each queried ruler/window it
  releases only a sealed named verdict (within / outside), never the
  readings.

Round lifecycle: ``open`` rounds may take readings and issue charts;
``close_round`` seals a closure; appending to a closed round is refused;
``reopen_round`` requires a valid issued reopen order whose identity is
confirmed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .inquiry import (
    Inquiry,
    Testimony,
    VERDICT_OUTSIDE,
    VERDICT_WITHIN,
)
from .loo import LooChart, check_chart_payload, compute_loo
from .readings import (
    Reading,
    ReadingSeal,
    Round,
    RoundGateError,
    certified_readings,
)
from .seals import (
    ConfirmedIdentity,
    IssuanceLedger,
    IssuanceRecord,
    SealError,
    SealRegistry,
    SealedEnvelope,
)


@dataclass
class ChartIssuance:
    chart: LooChart
    envelope: SealedEnvelope
    ledger_seq: int
    confirmed: ConfirmedIdentity
    consistency_ok: bool
    consistency_problems: List[str]
    excluded_unverifiable: Tuple[str, ...]


@dataclass
class TestimonyIssuance:
    testimony: Testimony
    envelope: SealedEnvelope
    confirmed: ConfirmedIdentity


class CalibrationOffice:
    def __init__(
        self,
        registry: Optional[SealRegistry] = None,
        ledger: Optional[IssuanceLedger] = None,
        reading_guard: Optional[ReadingSeal] = None,
        office_id: str = "CAL-OFFICE-01",
    ) -> None:
        self.registry = registry or SealRegistry()
        self.ledger = ledger or IssuanceLedger()
        self.reading_guard = reading_guard
        self.office_id = office_id
        self.projects: Dict[str, dict] = {}
        self.rounds: Dict[str, Round] = {}
        self.charts: Dict[str, LooChart] = {}
        self.chart_envelopes: Dict[str, SealedEnvelope] = {}
        self._charts_by_ruler: Dict[str, List[str]] = {}
        self._chart_counter = 0
        self._testimony_counter = 0

    # -- project accuracy control (检定方按项目控准) --------------------------
    def register_project(self, project_id: str, accuracy_control: dict) -> dict:
        self.projects[project_id] = dict(accuracy_control)
        return self.projects[project_id]

    # -- rounds --------------------------------------------------------------
    def new_round(
        self,
        round_id: str,
        ruler_id: str,
        fixture_id: str,
        readings: Optional[List[Reading]] = None,
    ) -> Round:
        if round_id in self.rounds:
            raise ValueError(f"round {round_id!r} already exists")
        rnd = Round(round_id=round_id, ruler_id=ruler_id, fixture_id=fixture_id,
                    readings=list(readings or []))
        self.rounds[round_id] = rnd
        return rnd

    def add_reading(self, round_id: str, reading: Reading) -> Round:
        rnd = self.rounds[round_id]
        rnd.add_reading(reading)  # raises RoundGateError when closed
        return rnd

    def close_round(self, round_id: str, *, material_id: str, issued_at: str,
                    closure_id: Optional[str] = None) -> IssuanceRecord:
        rnd = self.rounds[round_id]
        if rnd.status == "closed":
            raise RoundGateError(f"round {round_id} already closed")
        good, bad = certified_readings(rnd, self.reading_guard)
        analysis = compute_loo(good, ruler_id=rnd.ruler_id, round_id=rnd.round_id)
        cid = closure_id or f"CLOSE-{round_id}"
        payload = {
            "kind": "round_closure",
            "round_id": round_id,
            "ruler_id": rnd.ruler_id,
            "fixture_id": rnd.fixture_id,
            "closed_at": issued_at,
            "n_unique_verified": len(good),
            "excluded_unverifiable": bad,
            "loo_interval": analysis.interval_text(),
            "min_endpoint": analysis.min_endpoint.as_dict(),
            "max_endpoint": analysis.max_endpoint.as_dict(),
            "open_chart_ids": list(self._charts_by_ruler.get(rnd.ruler_id, [])),
        }
        env = self.registry.issue(
            kind="round_closure", artifact_id=cid, issuer_id=self.office_id,
            material_id=material_id, payload=payload, issued_at=issued_at,
        )
        rec = self.ledger.add(self.registry, env)
        rnd.status = "closed"
        rnd.log(issued_at, "closed", by=self.office_id, closure_id=cid,
                material_id=material_id)
        return rec

    def reopen_round(self, round_id: str, reopen_envelope: SealedEnvelope) -> Round:
        """Apply a verified, actually-issued reopen order."""
        confirmed = self.registry.verify(reopen_envelope)  # raises SealError
        if reopen_envelope.kind != "reopen_order":
            raise SealError(f"expected reopen_order envelope, got {reopen_envelope.kind}")
        payload = reopen_envelope.payload
        if payload.get("round_id") != round_id:
            raise SealError(
                f"reopen order targets {payload.get('round_id')!r} not {round_id!r}"
            )
        rnd = self.rounds[round_id]
        if rnd.status != "closed":
            raise RoundGateError(f"round {round_id} is not closed (status={rnd.status})")
        rnd.status = "reopened"
        rnd.revision += 1
        rnd.log(
            reopen_envelope.issued_at, "reopened", by=confirmed.issuer_id,
            reopen_order_id=reopen_envelope.artifact_id,
            material_id=reopen_envelope.material_id,
            reason=payload.get("reason", ""),
        )
        return rnd

    # -- route A: chart issuance --------------------------------------------
    def issue_chart(
        self,
        round_id: str,
        *,
        material_id: str,
        project_id: str,
        issued_at: str,
        chart_id: Optional[str] = None,
        identity_id: Optional[str] = None,
        revision: Optional[str] = None,
        supersedes: Optional[str] = None,
        extra_control: Optional[dict] = None,
    ) -> ChartIssuance:
        if project_id not in self.projects:
            raise RoundGateError(
                f"project {project_id!r} is not registered for accuracy control"
            )
        rnd = self.rounds[round_id]
        if rnd.status == "closed":
            raise RoundGateError(
                f"round {round_id} is closed; issue a verified reopen order first"
            )
        good, bad = certified_readings(rnd, self.reading_guard)
        analysis = compute_loo(good, ruler_id=rnd.ruler_id, round_id=rnd.round_id)

        self._chart_counter += 1
        cid = chart_id or f"CHART-{rnd.ruler_id}-{self._chart_counter:03d}"
        rev = revision or f"v{rnd.revision}"
        ident = identity_id or f"CAL-ID::{rnd.ruler_id}::{round_id}::{rev}#{self._chart_counter:03d}"
        control = dict(self.projects[project_id])
        if extra_control:
            control.update(extra_control)
        chart = LooChart(
            chart_id=cid,
            identity_id=ident,
            issuer_id=self.office_id,
            ruler_id=rnd.ruler_id,
            fixture_id=rnd.fixture_id,
            round_id=round_id,
            revision=rev,
            project_id=project_id,
            project_control=control,
            issued_at=issued_at,
            analysis=analysis,
            seal_material_id=material_id,
            supersedes=supersedes,
            excluded_unverifiable=tuple(bad),
        )
        payload = chart.payload()
        ok, problems = check_chart_payload(payload)
        if not ok:  # internal consistency must hold before sealing
            raise RoundGateError(f"chart self-check failed: {problems}")
        env = self.registry.issue(
            kind="loo_chart", artifact_id=cid, issuer_id=self.office_id,
            material_id=material_id, payload=payload, issued_at=issued_at,
        )
        rec = self.ledger.add(self.registry, env)
        self.charts[cid] = chart
        self.chart_envelopes[cid] = env
        self._charts_by_ruler.setdefault(rnd.ruler_id, []).append(cid)
        confirmed = self.registry.verify(env)
        return ChartIssuance(chart, env, rec.seq, confirmed, ok, problems, tuple(bad))

    def latest_chart(self, ruler_id: str) -> Optional[LooChart]:
        ids = self._charts_by_ruler.get(ruler_id)
        if not ids:
            return None
        return self.charts[ids[-1]]

    def verify_chart_envelope(self, env: SealedEnvelope) -> Tuple[ConfirmedIdentity, bool, List[str]]:
        confirmed = self.registry.verify(env)
        ok, problems = check_chart_payload(env.payload)
        return confirmed, ok, problems

    # -- route B: range-only named testimony ---------------------------------
    def answer_inquiry(
        self,
        inquiry: Inquiry,
        *,
        material_id: str,
        issued_at: str,
    ) -> List[TestimonyIssuance]:
        out: List[TestimonyIssuance] = []
        for item in inquiry.items:
            chart = self.latest_chart(item.ruler_id)
            if chart is None:
                raise RoundGateError(f"no issued chart for ruler {item.ruler_id!r}")
            verdict = chart.evaluate(item.window)
            code = VERDICT_WITHIN if verdict.fits else VERDICT_OUTSIDE
            self._testimony_counter += 1
            tid = f"TEST-{inquiry.inquiry_id}-{item.request_id}"
            testimony = Testimony(
                testimony_id=tid,
                inquiry_id=inquiry.inquiry_id,
                customer_id=inquiry.customer_id,
                ruler_id=item.ruler_id,
                issuer_id=self.office_id,
                window=item.window,
                verdict=code,
                backed_identity_id=chart.identity_id,
                issued_at=issued_at,
            )
            payload = testimony.public_payload()
            env = self.registry.issue(
                kind="named_testimony", artifact_id=tid, issuer_id=self.office_id,
                material_id=material_id, payload=payload, issued_at=issued_at,
            )
            testimony.envelope = env
            confirmed = self.registry.verify(env)
            self.ledger.add(self.registry, env)
            out.append(TestimonyIssuance(testimony, env, confirmed))
        return out

    # -- archive re-verification ("旧出证各用当时材料重验") -------------------
    def reverify_artifact(self, artifact_id: str) -> ConfirmedIdentity:
        rec = self.ledger.by_artifact(artifact_id)
        if rec is None:
            raise KeyError(f"no issuance record for {artifact_id}")
        return rec.reverify()

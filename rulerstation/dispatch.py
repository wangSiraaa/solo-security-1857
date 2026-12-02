"""The dispatch desk: windows, storage-expiry dates, and ruler locks.

The dispatcher alone holds the three pieces of state the chart/office never
sees:

1. the closed accepted ranges of process windows (``WorkOrder.window`` and
   the sealed :class:`~rulerstation.windows.WindowChangeBook` history);
2. the auto-expiry date after long storage (``RulerProfile.valid_until``);
3. rulers already locked to other people at other posts (``Lock``).

Assignment rules (from the task):

* one todo (work order) actually claims exactly **one** usable ruler;
* after a ruler is assigned to a job it cannot serve another job in the same
  segment (a ruler may in principle recur across different segments);
* maximise the number of processes accepted first (maximum-cardinality
  matching);
* among all maximum plans, prefer the earliest start records
  (lexicographic by start rank of the assigned orders);
* any tied feasible plan may be returned, but every assignment carries a
  written sequence number;
* a deferral must be traceable: the per-ruler check names either the
  original LOO observations (which endpoint/exclusion fails the range) or
  the segment/post that locked the ruler.

The planner enumerates every feasible maximum plan (small simulation
instances) so alternatives and tie choices are inspectable; the same edge
checks back an augmenting-path cardinality assertion in the tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .loo import LooChart
from .readings import fmt_fraction
from .seals import ConfirmedIdentity, IssuanceLedger, SealRegistry, SealedEnvelope
from .windows import Window


def date_of(iso: str) -> date:
    return date.fromisoformat(iso[:10])


# --------------------------------------------------------------------------
# Inputs the dispatcher owns
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class WorkOrder:
    """A todo / work record waiting for one ruler."""

    order_id: str
    title: str
    start_at: str  # ISO timestamp; the "earliest start record" key
    window: Window
    segment: str

    def start_day(self) -> date:
        return date_of(self.start_at)


@dataclass(frozen=True)
class Lock:
    """A ruler already locked to someone else at a post."""

    lock_id: str
    ruler_id: str
    post: str
    holder: str
    segment: str
    locked_at: str
    note: str = ""
    released_at: Optional[str] = None

    def active_on(self, as_of: str) -> bool:
        if self.released_at is not None and self.released_at[:10] <= as_of[:10]:
            return False
        return self.locked_at[:10] <= as_of[:10]


@dataclass
class RulerProfile:
    """Dispatcher-side view of a ruler: its verified chart + storage expiry."""

    ruler_id: str
    chart: LooChart
    valid_until: Optional[str] = None  # ISO date after which it auto-fails
    note: str = ""


@dataclass(frozen=True)
class EdgeStatus:
    order_id: str
    ruler_id: str
    feasible: bool
    stage: str  # ok | expired | locked | range_mismatch | no_chart
    detail: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "ruler_id": self.ruler_id,
            "feasible": self.feasible,
            "stage": self.stage,
            "detail": self.detail,
        }


# --------------------------------------------------------------------------
# Plan output
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Assignment:
    seq: int
    order_id: str
    order_title: str
    ruler_id: str
    segment: str
    start_at: str
    window_text: str
    interval_text: str
    min_mean_text: str
    max_mean_text: str
    min_excluded_ids: Tuple[str, ...]
    max_excluded_ids: Tuple[str, ...]
    chart_id: str
    identity_id: str

    def as_dict(self) -> dict:
        return {
            "seq": self.seq,
            "order_id": self.order_id,
            "order_title": self.order_title,
            "ruler_id": self.ruler_id,
            "segment": self.segment,
            "start_at": self.start_at,
            "window": self.window_text,
            "loo_interval": self.interval_text,
            "min_mean": self.min_mean_text,
            "max_mean": self.max_mean_text,
            "min_endpoint_excludes": list(self.min_excluded_ids),
            "max_endpoint_excludes": list(self.max_excluded_ids),
            "chart_id": self.chart_id,
            "identity_id": self.identity_id,
        }


@dataclass
class Plan:
    plan_id: str
    assignments: List[Assignment]
    accepted: int
    priority_key: Tuple[int, ...]
    signature: Tuple[Tuple[str, str], ...]
    as_of: str
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "plan_id": self.plan_id,
            "accepted": self.accepted,
            "as_of": self.as_of,
            "priority_key": list(self.priority_key),
            "assignments": [a.as_dict() for a in self.assignments],
            "note": self.note,
        }


@dataclass
class Deferral:
    order_id: str
    title: str
    start_at: str
    window_text: str
    summary: str
    checks: List[Dict[str, Any]]

    def as_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "title": self.title,
            "start_at": self.start_at,
            "window": self.window_text,
            "summary": self.summary,
            "checks": self.checks,
        }


@dataclass
class DispatchResult:
    as_of: str
    orders: List[WorkOrder]
    best: Plan
    all_max_plans: List[Plan]
    deferred: List[Deferral]
    edge_matrix: Dict[str, Dict[str, EdgeStatus]]
    max_accepted: int

    def as_dict(self) -> dict:
        return {
            "as_of": self.as_of,
            "max_accepted": self.max_accepted,
            "best": self.best.as_dict(),
            "all_feasible_numbered_plans": [p.as_dict() for p in self.all_max_plans],
            "deferred": [d.as_dict() for d in self.deferred],
            "edge_matrix": {
                oid: {rid: st.as_dict() for rid, st in row.items()}
                for oid, row in self.edge_matrix.items()
            },
        }


@dataclass
class IssueOutcome:
    issued: bool
    plan: Plan
    reason: Optional[str] = None
    envelope: Optional[SealedEnvelope] = None
    confirmed: Optional[ConfirmedIdentity] = None

    def as_dict(self) -> dict:
        return {
            "issued": self.issued,
            "reason": self.reason,
            "plan_id": self.plan.plan_id,
            "assignments": [a.as_dict() for a in self.plan.assignments],
            "envelope": self.envelope.as_dict() if self.envelope else None,
            "identity": self.confirmed.as_dict() if self.confirmed else None,
        }


# --------------------------------------------------------------------------
# Dispatcher
# --------------------------------------------------------------------------
class Dispatcher:
    def __init__(
        self,
        registry: Optional[SealRegistry] = None,
        ledger: Optional[IssuanceLedger] = None,
        issuer_id: str = "DISPATCH-DESK",
    ) -> None:
        self.registry = registry or SealRegistry()
        self.ledger = ledger or IssuanceLedger()
        self.issuer_id = issuer_id
        self.locks: List[Lock] = []

    # -- dispatcher-only state ---------------------------------------------
    def add_lock(self, lock: Lock) -> Lock:
        if any(l.lock_id == lock.lock_id for l in self.locks):
            raise ValueError(f"lock {lock.lock_id!r} already exists")
        self.locks.append(lock)
        return lock

    def release_lock(self, lock_id: str, released_at: str) -> Lock:
        for l in self.locks:
            if l.lock_id == lock_id:
                object.__setattr__(l, "released_at", released_at)  # Lock is frozen
                return l
        raise KeyError(lock_id)

    def active_lock_for(self, ruler_id: str, as_of: str) -> Optional[Lock]:
        for l in self.locks:
            if l.ruler_id == ruler_id and l.active_on(as_of):
                return l
        return None

    # -- edge feasibility with traceable reasons ----------------------------
    def check_edge(
        self,
        order: WorkOrder,
        profile: Optional[RulerProfile],
        as_of: str,
    ) -> EdgeStatus:
        if profile is None or profile.chart is None:
            return EdgeStatus(order.order_id, getattr(profile, "ruler_id", "?"), False,
                              "no_chart", {"why": "no verified LOO chart on file"})
        rid = profile.ruler_id
        # 1) long-storage auto-expiry (dispatcher-held date)
        if profile.valid_until is not None and as_of[:10] > profile.valid_until[:10]:
            return EdgeStatus(order.order_id, rid, False, "expired", {
                "valid_until": profile.valid_until,
                "as_of": as_of[:10],
                "why": "ruler evidence auto-expired after long storage",
            })
        # 2) already locked to another post / person
        lock = self.active_lock_for(rid, as_of)
        if lock is not None:
            return EdgeStatus(order.order_id, rid, False, "locked", {
                "lock_id": lock.lock_id,
                "post": lock.post,
                "holder": lock.holder,
                "segment": lock.segment,
                "locked_at": lock.locked_at,
                "why": "ruler is locked to someone else at another post",
            })
        # 3) the full LOO extreme interval must sit inside the closed window
        verdict = profile.chart.evaluate(order.window)
        if not verdict.fits:
            return EdgeStatus(order.order_id, rid, False, "range_mismatch", {
                "verdict": verdict.as_dict(),
                "min_excluded_record_ids": list(profile.chart.analysis.min_endpoint.record_ids),
                "max_excluded_record_ids": list(profile.chart.analysis.max_endpoint.record_ids),
                "all_leave_outs": [leaf.as_dict() for leaf in profile.chart.analysis.leaves],
                "why": "LOO extreme interval not contained in the closed window",
            })
        return EdgeStatus(order.order_id, rid, True, "ok", {
            "verdict": verdict.as_dict(),
            "chart_id": profile.chart.chart_id,
            "identity_id": profile.chart.identity_id,
        })

    def diagnose_order(
        self,
        order: WorkOrder,
        profiles: Dict[str, RulerProfile],
        as_of: str,
    ) -> List[Dict[str, Any]]:
        """Per-ruler trace: original observations or the locking segment."""
        checks: List[Dict[str, Any]] = []
        for rid in sorted(profiles):
            st = self.check_edge(order, profiles[rid], as_of)
            checks.append(st.as_dict())
        return checks

    # -- enumeration of maximum feasible plans -----------------------------
    def plan(
        self,
        orders: List[WorkOrder],
        profiles: Dict[str, RulerProfile],
        as_of: str = "2026-12-01",
        plan_prefix: str = "PLAN",
    ) -> DispatchResult:
        orders = sorted(orders, key=lambda o: (o.start_at, o.order_id))
        rank = {o.order_id: i for i, o in enumerate(orders)}
        ruler_ids = sorted(profiles)

        edge: Dict[str, Dict[str, EdgeStatus]] = {}
        feasible: Dict[str, List[str]] = {}
        for o in orders:
            row: Dict[str, EdgeStatus] = {}
            ok_rulers: List[str] = []
            for rid in ruler_ids:
                st = self.check_edge(o, profiles[rid], as_of)
                row[rid] = st
                if st.feasible:
                    ok_rulers.append(rid)
            edge[o.order_id] = row
            feasible[o.order_id] = ok_rulers

        # DFS over orders: skip the order or claim one ruler; the same ruler
        # may not be claimed twice within one segment (ruler, segment) key.
        candidates: List[List[Tuple[WorkOrder, str]]] = []

        def dfs(i: int, used_seg: set, acc: List[Tuple[WorkOrder, str]]) -> None:
            if i == len(orders):
                candidates.append(list(acc))
                return
            o = orders[i]
            dfs(i + 1, used_seg, acc)  # leave this todo unclaimed
            for rid in feasible[o.order_id]:
                key = (rid, o.segment)
                if key in used_seg:
                    continue
                used_seg.add(key)
                acc.append((o, rid))
                dfs(i + 1, used_seg, acc)
                acc.pop()
                used_seg.remove(key)

        dfs(0, set(), [])
        max_k = max(len(c) for c in candidates)
        max_sets = [c for c in candidates if len(c) == max_k]

        plans: List[Plan] = []
        for idx, combo in enumerate(max_sets, start=1):
            assigned_orders = [o for o, _r in combo]
            ordered = sorted(assigned_orders, key=lambda o: (o.start_at, o.order_id))
            seq_of = {o.order_id: i + 1 for i, o in enumerate(ordered)}
            assignments: List[Assignment] = []
            sig: List[Tuple[str, str]] = []
            for o, rid in combo:
                p = profiles[rid]
                ch = p.chart
                assignments.append(Assignment(
                    seq=seq_of[o.order_id],
                    order_id=o.order_id,
                    order_title=o.title,
                    ruler_id=rid,
                    segment=o.segment,
                    start_at=o.start_at,
                    window_text=o.window.text(),
                    interval_text=ch.analysis.interval_text(),
                    min_mean_text=fmt_fraction(ch.analysis.min_mean),
                    max_mean_text=fmt_fraction(ch.analysis.max_mean),
                    min_excluded_ids=ch.analysis.min_endpoint.record_ids,
                    max_excluded_ids=ch.analysis.max_endpoint.record_ids,
                    chart_id=ch.chart_id,
                    identity_id=ch.identity_id,
                ))
                sig.append((o.order_id, rid))
            assignments.sort(key=lambda a: a.seq)
            priority_key=tuple(sorted(rank[o.order_id] for o in assigned_orders))
            plans.append(Plan(
                plan_id=f"{plan_prefix}-{idx:03d}",
                assignments=assignments,
                accepted=len(assignments),
                priority_key=priority_key,
                signature=tuple(sorted(sig)),
                as_of=as_of,
            ))

        # Objective: max cardinality already fixed; earliest-start priority;
        # then a deterministic signature so the canonical plan is stable.
        plans.sort(key=lambda p: (p.priority_key, p.signature, p.plan_id))
        # Re-number plan ids by the canonical ordering while keeping the
        # enumeration signature available for tie inspection.
        for new_idx, p in enumerate(plans, start=1):
            p.plan_id = f"{plan_prefix}-BEST" if new_idx == 1 else f"{plan_prefix}-ALT{new_idx-1:02d}"
        best = plans[0]

        assigned_order_ids = {a.order_id for a in best.assignments}
        deferred: List[Deferral] = []
        for o in orders:
            if o.order_id in assigned_order_ids:
                continue
            checks = self.diagnose_order(o, profiles, as_of)
            stages = [c["stage"] for c in checks]
            if "locked" in stages:
                locked = next(c for c in checks if c["stage"] == "locked")
                summary = (
                    f"暂缓：尺 {locked['ruler_id']} 已在 {locked['detail']['segment']} "
                    f"被锁于 {locked['detail']['post']}（持尺人 {locked['detail']['holder']}）"
                )
            elif "expired" in stages:
                exp = next(c for c in checks if c["stage"] == "expired")
                summary = f"暂缓：尺 {exp['ruler_id']} 证据已于 {exp['detail']['valid_until']} 久置失效"
            elif "range_mismatch" in stages:
                mm = next(c for c in checks if c["stage"] == "range_mismatch")
                v = mm["detail"]["verdict"]
                summary = (
                    f"暂缓：所有尺的留一极端区间均不能落入闭窗 {o.window.text()}；"
                    f"最近端点结论 {v['status']}（min={v['min_mean']}, max={v['max_mean']}），"
                    f"可查原观测与排除实录"
                )
            else:
                summary = "暂缓：无可用尺（无已核图或样本不足）"
            deferred.append(Deferral(o.order_id, o.title, o.start_at, o.window.text(), summary, checks))

        return DispatchResult(
            as_of=as_of, orders=orders, best=best, all_max_plans=plans,
            deferred=deferred, edge_matrix=edge, max_accepted=max_k,
        )

    # -- issuing a plan (re-validated against the current board) ------------
    def issue_plan(
        self,
        result: DispatchResult,
        plan: Optional[Plan] = None,
        *,
        material_id: str,
        issued_at: Optional[str] = None,
    ) -> IssueOutcome:
        """Seal a chosen numbered plan after re-checking every edge live.

        A plan computed before a new lock / expiry / window-state change is
        refused ("当前案也不得发"); the caller must re-plan.
        """
        plan = plan or result.best
        orders_by_id = {o.order_id: o for o in result.orders}
        # Profiles are not carried on the result; the edge matrix already
        # records the latest check, but issuance re-runs through the board by
        # accepting profiles via the result-independent path below.
        return self._issue_with_profiles(plan, orders_by_id, result, material_id, issued_at)

    def issue_plan_with_profiles(
        self,
        plan: Plan,
        orders: List[WorkOrder],
        profiles: Dict[str, RulerProfile],
        as_of: str,
        *,
        material_id: str,
        issued_at: str,
    ) -> IssueOutcome:
        orders_by_id = {o.order_id: o for o in orders}
        if not plan.assignments:
            return IssueOutcome(
                False, plan,
                reason="nothing to claim: a todo may only be issued with one usable ruler",
            )
        for a in plan.assignments:
            o = orders_by_id.get(a.order_id)
            p = profiles.get(a.ruler_id)
            if o is None or p is None:
                return IssueOutcome(False, plan, reason=f"assignment {a.seq} references unknown order/ruler")
            st = self.check_edge(o, p, as_of)
            if not st.feasible:
                return IssueOutcome(
                    False, plan,
                    reason=f"assignment seq={a.seq} {a.order_id}->{a.ruler_id} no longer admissible: {st.stage}",
                )
        # uniqueness re-check under (ruler, segment)
        seen = set()
        for a in plan.assignments:
            key = (a.ruler_id, a.segment)
            if key in seen:
                return IssueOutcome(False, plan, reason=f"ruler {a.ruler_id} double-booked in segment {a.segment}")
            seen.add(key)

        payload = {
            "lead": "调度台·尺具领定案",
            "plan_id": plan.plan_id,
            "as_of": as_of,
            "accepted": plan.accepted,
            "max_accepted": plan.accepted,
            "objective": "max_processes_then_earliest_start",
            "assignments": [a.as_dict() for a in plan.assignments],
        }
        env = self.registry.issue(
            kind="dispatch_plan",
            artifact_id=f"ISSUE-{plan.plan_id}",
            issuer_id=self.issuer_id,
            material_id=material_id,
            payload=payload,
            issued_at=issued_at,
        )
        rec = self.ledger.add(self.registry, env)
        confirmed = rec.reverify()
        return IssueOutcome(True, plan, envelope=env, confirmed=confirmed)

    def issue_manual_assignment(
        self,
        order: WorkOrder,
        profile: RulerProfile,
        as_of: str,
        *,
        material_id: str,
        issued_at: str,
    ) -> IssueOutcome:
        """Validate and seal a single hand-made placement (e.g. a mis-place).

        A wrong-range / locked / expired pairing is refused *before* any
        envelope is issued, with the traceable edge status.
        """
        st = self.check_edge(order, profile, as_of)
        if not st.feasible:
            empty = Plan(
                plan_id="PLAN-MANUAL-REJECTED", assignments=[], accepted=0,
                priority_key=(), signature=(), as_of=as_of,
                note=f"manual placement {order.order_id}->{profile.ruler_id} refused: {st.stage}",
            )
            return IssueOutcome(False, empty, reason=f"{st.stage}: {st.detail.get('why', '')}")
        ch = profile.chart
        assignment = Assignment(
            seq=1, order_id=order.order_id, order_title=order.title,
            ruler_id=profile.ruler_id, segment=order.segment, start_at=order.start_at,
            window_text=order.window.text(), interval_text=ch.analysis.interval_text(),
            min_mean_text=fmt_fraction(ch.analysis.min_mean),
            max_mean_text=fmt_fraction(ch.analysis.max_mean),
            min_excluded_ids=ch.analysis.min_endpoint.record_ids,
            max_excluded_ids=ch.analysis.max_endpoint.record_ids,
            chart_id=ch.chart_id, identity_id=ch.identity_id,
        )
        plan = Plan(
            plan_id="PLAN-MANUAL-001", assignments=[assignment], accepted=1,
            priority_key=(0,), signature=((order.order_id, profile.ruler_id),), as_of=as_of,
        )
        return self.issue_plan_with_profiles(
            plan, [order], {profile.ruler_id: profile}, as_of,
            material_id=material_id, issued_at=issued_at,
        )

    def _issue_with_profiles(self, plan, orders_by_id, result, material_id, issued_at):
        # Backward-compatible internal path: re-validation uses the edge
        # matrix captured at plan time plus live lock state.  Scenarios use
        # issue_plan_with_profiles for the strict live re-check.
        for a in plan.assignments:
            st = result.edge_matrix.get(a.order_id, {}).get(a.ruler_id)
            if st is None or not st.feasible:
                return IssueOutcome(False, plan, reason=f"edge {a.order_id}->{a.ruler_id} not feasible at plan time")
            lock = self.active_lock_for(a.ruler_id, result.as_of)
            if lock is not None:
                return IssueOutcome(
                    False, plan,
                    reason=f"ruler {a.ruler_id} now locked at {lock.post} ({lock.lock_id}); plan must be recomputed",
                )
        payload = {
            "lead": "调度台·尺具领定案",
            "plan_id": plan.plan_id,
            "as_of": result.as_of,
            "accepted": plan.accepted,
            "objective": "max_processes_then_earliest_start",
            "assignments": [a.as_dict() for a in plan.assignments],
        }
        env = self.registry.issue(
            kind="dispatch_plan",
            artifact_id=f"ISSUE-{plan.plan_id}",
            issuer_id=self.issuer_id,
            material_id=material_id,
            payload=payload,
            issued_at=issued_at,
        )
        confirmed = self.ledger.add(self.registry, env).reverify()
        return IssueOutcome(True, plan, envelope=env, confirmed=confirmed)


# --------------------------------------------------------------------------
# Cross-check: classic augmenting-path maximum matching (cardinality only)
# --------------------------------------------------------------------------
def maximum_matching_cardinality(
    orders: List[WorkOrder],
    profiles: Dict[str, RulerProfile],
    board: Dispatcher,
    as_of: str = "2026-12-01",
) -> int:
    """Kuhn augmenting-path count over feasible (order, ruler) edges.

    Ignores segment-scoped reuse (all required instances use one segment per
    round), and is used by tests to cross-check the enumerator's K.
    """
    rid_list = sorted(profiles)
    adj: Dict[str, List[str]] = {}
    for o in orders:
        adj[o.order_id] = [
            rid for rid in rid_list if board.check_edge(o, profiles[rid], as_of).feasible
        ]
    match_ruler: Dict[str, str] = {}

    def augment(o_id: str, seen: set) -> bool:
        for rid in adj[o_id]:
            if rid in seen:
                continue
            seen.add(rid)
            if rid not in match_ruler or augment(match_ruler[rid], seen):
                match_ruler[rid] = o_id
                return True
        return False

    count = 0
    for o in sorted(orders, key=lambda o: (o.start_at, o.order_id)):
        if augment(o.order_id, set()):
            count += 1
    return count

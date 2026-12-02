"""Tests for the ruler leave-one-out station (stdlib runner / pytest both OK).

Every numeric anchor and every acceptance rule in the task statement is
covered here, including the exact worked example:

* 尺甲 [4, 4, 8] -> LOO means 4 (exclude the big 8) and 6 (exclude a 4);
* closed window [4, 6] -> 尺甲 goes to the earlier 甲 work order;
* the big record changed to 10 -> max 7 -> neither order may use 甲;
* restored data + an external-station lock on 甲 -> the current plan is not
  issued;
* two further rulers fit different ranges; mis-placing one leaves one order;
* five sealed window changes; one ratification of the big reading to another
  ruler under a new identity; one closed-round reopen -- all accepted on
  actually-issued, identity-confirmed envelopes, each group allowed its own
  sealing material.
"""

from __future__ import annotations

import json
from fractions import Fraction

from rulerstation import scenarios as S
from rulerstation.acceptance import accept_envelope
from rulerstation.dispatch import (
    Dispatcher,
    Lock,
    RulerProfile,
    WorkOrder,
    maximum_matching_cardinality,
)
from rulerstation.inquiry import AppointmentBook, Inquiry, InquiryItem
from rulerstation.loo import check_chart_payload, compute_loo
from rulerstation.readings import (
    Reading,
    ReadingSeal,
    Round,
    RoundGateError,
    certified_readings,
)
from rulerstation.scenarios import (
    AS_OF,
    MAT_CAL_REDO,
    MAT_CHART,
    MAT_CLOSE,
    MAT_DISPATCH_LEAD,
    MAT_DISPATCH_TAPE,
    MAT_RATIFY,
    MAT_REOPEN,
    MAT_TESTIMONY_NEW,
    MAT_TESTIMONY_OLD,
    PROJECT,
    W24,
    W46,
    W57,
    W8_10,
    build_world,
    signed_readings,
)
from rulerstation.seals import SealMaterial, SealRegistry, SealedEnvelope


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
class Raises:
    def __init__(self, exc_type):
        self.exc_type = exc_type
        self.value = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        assert exc_type is not None and issubclass(exc_type, self.exc_type), (
            f"expected {self.exc_type}, got {exc_type}"
        )
        self.value = exc
        return True


def specs_analysis(specs, ruler="尺甲", rid="R"):
    return S.plain_analysis(specs, ruler_id=ruler, round_id=rid)


# --------------------------------------------------------------------------
# 1. Leave-one-out numeric anchors (the task's exact example)
# --------------------------------------------------------------------------
def test_jia_three_loo_endpoints_exact():
    a = specs_analysis(S.JIA_SPECS)
    assert a.n == 3
    means = sorted(leaf.mean for leaf in a.leaves)
    assert means == [Fraction(4), Fraction(6), Fraction(6)]
    # min endpoint: delete exactly the large record 8
    assert a.min_mean == Fraction(4)
    assert a.min_endpoint.record_ids == ("JIA-R3",)
    assert a.min_endpoint.excluded[0].value == Fraction(8)
    # max endpoint: deleting either of the two distinct 4 records gives 6
    assert a.max_mean == Fraction(6)
    assert set(a.max_endpoint.record_ids) == {"JIA-R1", "JIA-R2"}
    assert all(r.value == Fraction(4) for r in a.max_endpoint.excluded)


def test_jia_window_4_6_is_closed_and_accepts_boundaries():
    a = specs_analysis(S.JIA_SPECS)
    v = a.evaluate(W46)
    assert v.fits and v.status == "within"
    # Closed interval: the envelope endpoints equal both bounds exactly.
    assert W46.contains(Fraction(4)) and W46.contains(Fraction(6))
    assert not W46.contains(Fraction(6, 1) + Fraction(1, 10))


def test_big_ten_lifts_max_to_seven_and_fails_both_orders():
    a = specs_analysis(S.JIA_BIG10_SPECS)
    assert a.min_mean == Fraction(4)
    assert a.min_endpoint.record_ids == ("JIA-R3",)  # the changed record is the 10
    assert a.max_mean == Fraction(7)
    assert set(a.max_endpoint.record_ids) == {"JIA-R1", "JIA-R2"}
    v = a.evaluate(W46)
    assert not v.fits and v.status == "above_upper"
    assert "7" in v.as_dict()["max_mean"]


def test_other_two_rulers_have_different_range_envelopes():
    low = specs_analysis(S.YI_LOW_SPECS, "尺乙", "YI")
    high = specs_analysis(S.BING_HIGH_SPECS, "尺丙", "BING")
    assert (low.min_mean, low.max_mean) == (Fraction(5, 2), Fraction(7, 2))   # [2.5, 3.5]
    assert (high.min_mean, high.max_mean) == (Fraction(17, 2), Fraction(19, 2))  # [8.5, 9.5]
    assert low.evaluate(W24).fits and not low.evaluate(W8_10).fits
    assert high.evaluate(W8_10).fits and not high.evaluate(W24).fits


def test_six_repeats_one_large_endpoints():
    case = S.scenario_six_repeats()
    a = case.analysis
    assert a.n == 6
    assert a.min_mean == Fraction(4)
    assert a.min_endpoint.record_ids == ("SIX-R6",)  # the single 8
    assert a.max_mean == Fraction(24, 5)  # (4*4 + 8)/5
    assert len(a.max_endpoint.excluded) == 5  # any of the five 4 records
    # The opening question: this ruler's envelope [4, 4.8] can take the [4,6]
    # next process even though one of the six repeats was unusually large.
    assert a.evaluate(W46).fits


def test_loo_math_for_n_four_reopen_set():
    specs = [
        ("D1", 5, "s1", 1, ""), ("D2", 5, "s2", 2, ""),
        ("D3", 7, "s3", 3, ""), ("D4", 6, "s4", 4, ""),
    ]
    a = specs_analysis(specs)
    assert a.min_mean == Fraction(16, 3) and a.min_endpoint.record_ids == ("D3",)
    assert a.max_mean == 6 and set(a.max_endpoint.record_ids) == {"D1", "D2"}


def test_compute_loo_rejects_below_three():
    two = [Reading.make("r1", 4, seq=1), Reading.make("r2", 8, seq=2)]
    with Raises(Exception):
        compute_loo(two)  # default min_n=3


# --------------------------------------------------------------------------
# 2. Dedup, per-record verifiability, round gate
# --------------------------------------------------------------------------
def test_duplicate_import_same_original_does_not_grow_sample():
    case = S.scenario_duplicate_import()
    assert case.unique_count == 3
    assert case.reimport_twice_count == 3
    assert case.analysis.n == 3
    assert case.analysis.min_mean == 4 and case.analysis.max_mean == 6


def test_equal_values_are_separate_actual_records():
    # Two 4s with distinct source ids must both survive dedup.
    rnd = Round("R", "尺甲", "ZJ")
    rnd.add_reading(Reading.make("a", 4, source_id="S1", seq=1))
    rnd.add_reading(Reading.make("b", 4, source_id="S2", seq=2))
    rnd.add_reading(Reading.make("c", 8, source_id="S3", seq=3))
    assert len(rnd.unique_readings()) == 3


def test_reading_seal_sign_verify_and_tamper():
    guard = ReadingSeal(key=b"test-reading-key")
    r = guard.sign("rec-1", 4.5, source_id="src-1", seq=1)
    assert guard.verify(r)
    tampered = Reading(r.record_id, 5, r.source_id, r.seq, r.taken_at, r.tag)
    assert not guard.verify(tampered)
    assert not guard.verify(Reading.make("x", 1))  # no tag


def test_round_gate_refuses_two_readings_and_tampered_record():
    case = S.scenario_under_three()
    assert "need >= 3" in case.too_few_error
    assert "JIA-R3" in case.tampered_error  # the forged-tag record is excluded
    assert "need >= 3" in case.tampered_error


def test_certified_readings_reports_bad_without_guard_passes():
    world = build_world()
    readings = signed_readings(world, S.JIA_SPECS)
    rnd = Round("R", "尺甲", "ZJ", readings)
    good, bad = certified_readings(rnd, world.guard)
    assert len(good) == 3 and bad == []


# --------------------------------------------------------------------------
# 3. Sealing / identity / issuance
# --------------------------------------------------------------------------
def test_seal_issue_verify_and_tamper():
    reg = SealRegistry()
    mat = reg.register(SealMaterial("M1", "wax", "ISSUER-A", b"k1"))
    env = reg.issue(kind="loo_chart", artifact_id="A1", issuer_id="ISSUER-A",
                    material_id="M1", payload={"x": 1}, issued_at="2026-12-01T00:00:00+08:00")
    conf = reg.verify(env)
    assert conf.issuer_id == "ISSUER-A" and conf.material_kind == "wax"
    # tamper payload after signing
    import dataclasses

    bad = dataclasses.replace(env, payload={"x": 2})
    assert not accept_envelope(reg, bad).ok
    # issuer not bound to material
    with Raises(Exception):
        reg.issue(kind="x", artifact_id="A2", issuer_id="ISSUER-B",
                  material_id="M1", payload={}, issued_at="t")
    # unknown material
    with Raises(Exception):
        reg.get("NOPE")


def test_acceptance_helper_expected_issuer():
    world = S.scenario_main_assignment().world
    case = S.scenario_main_assignment()
    acc = accept_envelope(world.registry, case.issue.envelope, expected_issuer="DISPATCH-DESK")
    assert acc.ok and acc.report["identity_confirmed"] is True
    bad = accept_envelope(world.registry, case.issue.envelope, expected_issuer="RATIFY-BOARD-01")
    assert not bad.ok


def test_ledger_snapshot_reverifies_with_then_material_without_registry():
    rat = S.scenario_ratification()
    # The ledger record carries the material key snapshot; reverify does not
    # depend on the live registry at all.
    rec = rat.world.ledger.by_artifact("CHART-JIA-001")
    conf = rec.reverify()
    assert conf.issuer_id == "CAL-OFFICE-01"
    assert conf.material_id == MAT_CHART


def test_project_accuracy_control_is_required():
    world = build_world()
    world.office.new_round("RX", "尺甲", "ZJ", signed_readings(world, S.JIA_SPECS))
    with Raises(RoundGateError):
        world.office.issue_chart("RX", material_id=MAT_CHART, project_id="UNREGISTERED",
                                 issued_at="2026-12-01T00:00:00+08:00")


def test_chart_payload_is_recheckable_and_tamper_visible():
    case = S.scenario_main_assignment()
    payload = case.chart_issuance.envelope.payload
    ok, problems = check_chart_payload(payload)
    assert ok, problems
    tampered = json.loads(json.dumps(payload))
    tampered["loo"]["max_endpoint"]["mean_num"] = 99
    ok2, problems2 = check_chart_payload(tampered)
    assert not ok2 and problems2


# --------------------------------------------------------------------------
# 4. Main dispatch case: 尺甲 -> earlier order, numbered sealed plan
# --------------------------------------------------------------------------
def test_main_case_assigns_earliest_order_with_sequence():
    case = S.scenario_main_assignment()
    r = case.result
    assert r.max_accepted == 1
    best = r.best
    assert len(best.assignments) == 1
    a = best.assignments[0]
    assert a.seq == 1
    assert a.order_id == "WO-JIA-EARLY"
    assert a.ruler_id == "尺甲"
    assert a.window_text == "[4, 6]" and a.interval_text == "[4, 6]"
    assert a.min_excluded_ids == ("JIA-R3",)
    assert set(a.max_excluded_ids) == {"JIA-R1", "JIA-R2"}
    assert case.issue.issued
    assert case.issue.confirmed.issuer_id == "DISPATCH-DESK"
    assert case.issue.envelope.kind == "dispatch_plan"
    # the sealed plan payload carries the numbered assignment
    assert case.issue.envelope.payload["assignments"][0]["seq"] == 1


def test_main_case_keeps_both_numbered_feasible_alternatives():
    case = S.scenario_main_assignment()
    plans = case.result.all_max_plans
    assert len(plans) == 2  # either work order can take the single ruler
    order_choices = {p.assignments[0].order_id for p in plans}
    assert order_choices == {"WO-JIA-EARLY", "WO-YI-LATE"}
    for p in plans:
        assert [a.seq for a in p.assignments] == [1]  # every case is numbered
    # canonical priority picks the earliest start record
    assert case.result.best.assignments[0].order_id == "WO-JIA-EARLY"


def test_kuhn_cardinality_matches_enumerator():
    case = S.scenario_main_assignment()
    k = maximum_matching_cardinality(case.orders, case.profiles, case.world.board, AS_OF)
    assert k == case.result.max_accepted == 1
    bt = S.scenario_big_ten()
    assert maximum_matching_cardinality(bt.orders, bt.profiles, bt.world.board, AS_OF) == 0
    # The range scenario's board already carries the misplacement lock, so its
    # live cardinality is the post-misplacement one (1), matching that result.
    ri = S.scenario_two_rulers_range_instance()
    k_mis = maximum_matching_cardinality(ri.orders, ri.profiles, ri.world.board, AS_OF)
    assert k_mis == ri.misplaced_result.max_accepted == 1
    # A fresh un-locked two-range world gives cardinality 2 by both engines.
    world = build_world()
    yv = world.office.new_round("Y", "尺乙", "Z1", signed_readings(world, S.YI_LOW_SPECS))
    bv = world.office.new_round("B", "尺丙", "Z2", signed_readings(world, S.BING_HIGH_SPECS))
    yci = world.office.issue_chart("Y", material_id=MAT_CHART, project_id=PROJECT,
                                   issued_at="t", chart_id="CY")
    bci = world.office.issue_chart("B", material_id=MAT_CHART, project_id=PROJECT,
                                   issued_at="t", chart_id="CB")
    profiles = {"尺乙": RulerProfile("尺乙", yci.chart), "尺丙": RulerProfile("尺丙", bci.chart)}
    orders = [
        WorkOrder("O-LOW", "low", "2026-12-01T08:00:00+08:00", W24, "SEG-M"),
        WorkOrder("O-HIGH", "high", "2026-12-01T09:00:00+08:00", W8_10, "SEG-M"),
    ]
    assert maximum_matching_cardinality(orders, profiles, world.board, AS_OF) == 2
    assert world.board.plan(orders, profiles, AS_OF).max_accepted == 2
    ex = S.scenario_expiry()
    assert maximum_matching_cardinality(ex.orders, ex.profiles, ex.world.board, AS_OF) == 1


# --------------------------------------------------------------------------
# 5. Big ten: neither order may use 甲
# --------------------------------------------------------------------------
def test_big_ten_blocks_both_orders_with_trace():
    case = S.scenario_big_ten()
    r = case.result
    assert r.max_accepted == 0 and r.best.assignments == []
    assert len(r.deferred) == 2
    for d in r.deferred:
        stages = [c["stage"] for c in d.checks]
        assert "range_mismatch" in stages
        mm = next(c for c in d.checks if c["stage"] == "range_mismatch")
        assert mm["detail"]["verdict"]["max_mean"] == "7"
        assert "原观测" in d.summary or "排除" in d.summary
    # an empty "plan" must not be issued as a 领定案
    assert not case.empty_issue.issued
    assert "nothing to claim" in case.empty_issue.reason


# --------------------------------------------------------------------------
# 6. External lock before issue -> current plan not issued
# --------------------------------------------------------------------------
def test_external_lock_refuses_current_plan_and_replans_empty():
    case = S.scenario_external_lock()
    # before the lock the earliest order got 甲
    assert case.result_before.best.assignments[0].order_id == "WO-JIA-EARLY"
    # the lock is exactly the dispatcher-held external-post lock
    assert case.lock.post == "外来工位-X3"
    assert case.lock.holder == "外来工位班组"
    # issuing the pre-lock plan now is refused
    assert not case.stale_issue.issued
    assert "locked" in case.stale_issue.reason
    # fresh planning accepts nothing and the deferral names the locking segment
    r = case.result_after
    assert r.max_accepted == 0
    d = r.deferred[0]
    lock_check = next(c for c in d.checks if c["stage"] == "locked")
    assert lock_check["detail"]["lock_id"] == "LK-EXT-01"
    assert lock_check["detail"]["segment"] == "SEG-AM"
    assert "外来工位-X3" in d.summary


# --------------------------------------------------------------------------
# 7. Two rulers / two ranges / misplacement
# --------------------------------------------------------------------------
def test_two_rulers_fit_different_ranges_and_serve_two_orders():
    case = S.scenario_two_rulers_range_instance()
    r = case.result
    assert r.max_accepted == 2
    seqs = [(a.seq, a.order_id, a.ruler_id) for a in r.best.assignments]
    assert seqs == [
        (1, "WO-LOW", "尺乙"),
        (2, "WO-HIGH", "尺丙"),
    ]  # seq follows earliest start
    assert case.issue.issued
    assert case.wrong_edge_high_to_yi.stage == "range_mismatch"
    assert case.wrong_edge_low_to_bing.stage == "range_mismatch"


def test_misplacing_one_ruler_leaves_only_one_order():
    case = S.scenario_two_rulers_range_instance()
    mr = case.misplaced_result
    assert mr.max_accepted == 1
    assert [(a.order_id, a.ruler_id) for a in mr.best.assignments] == [("WO-HIGH", "尺丙")]
    low = next(d for d in mr.deferred if d.order_id == "WO-LOW")
    stages = {c["ruler_id"]: c["stage"] for c in low.checks}
    assert stages["尺乙"] == "locked"          # misplaced/locked at the wrong post
    assert stages["尺丙"] == "range_mismatch"  # the other ruler fits the high range
    assert case.misplaced_issue.issued         # the surviving single assignment issues
    # the hand-made wrong-range placement is rejected with endpoint evidence
    assert not case.manual_wrong_issue.issued
    assert "range_mismatch" in case.manual_wrong_issue.reason


def test_segment_exclusivity_same_segment_blocks_reuse_other_segment_allows():
    world = build_world()
    ci = S.scenario_main_assignment().chart_issuance  # reuse a verified chart? separate world better:
    world2 = build_world()
    readings = signed_readings(world2, S.JIA_SPECS)
    world2.office.new_round("R", "尺甲", "ZJ", readings)
    chart = world2.office.issue_chart("R", material_id=MAT_CHART, project_id=PROJECT,
                                      issued_at="2026-11-28T10:00:00+08:00",
                                      chart_id="C1")
    profiles = {"尺甲": RulerProfile("尺甲", chart.chart, valid_until="2027-01-01")}
    same_seg = [
        WorkOrder("O1", "o1", "2026-12-01T08:00:00+08:00", W46, "SEG-A"),
        WorkOrder("O2", "o2", "2026-12-01T09:00:00+08:00", W46, "SEG-A"),
    ]
    res_same = world2.board.plan(same_seg, profiles, AS_OF)
    assert res_same.max_accepted == 1  # one ruler, same segment -> one job
    diff_seg = [
        WorkOrder("O1", "o1", "2026-12-01T08:00:00+08:00", W46, "SEG-A"),
        WorkOrder("O2", "o2", "2026-12-01T09:00:00+08:00", W46, "SEG-B"),
    ]
    res_diff = world2.board.plan(diff_seg, profiles, AS_OF)
    assert res_diff.max_accepted == 2  # scoped exclusivity is per segment


def test_tied_start_times_returns_a_numbered_feasible_plan():
    world = build_world()
    readings = signed_readings(world, S.JIA_SPECS)
    world.office.new_round("R", "尺甲", "ZJ", readings)
    chart = world.office.issue_chart("R", material_id=MAT_CHART, project_id=PROJECT,
                                     issued_at="2026-11-28T10:00:00+08:00", chart_id="C1")
    profiles = {"尺甲": RulerProfile("尺甲", chart.chart)}
    tied = [
        WorkOrder("O-X", "x", "2026-12-01T08:00:00+08:00", W46, "SEG-A"),
        WorkOrder("O-Y", "y", "2026-12-01T08:00:00+08:00", W46, "SEG-A"),
    ]
    res = world.board.plan(tied, profiles, AS_OF)
    assert res.max_accepted == 1
    assert res.best.assignments[0].seq == 1
    assert len(res.all_max_plans) == 2  # either written-sequence case is feasible


# --------------------------------------------------------------------------
# 8. Expiry
# --------------------------------------------------------------------------
def test_long_storage_expiry_auto_invalidates_and_boundary_holds():
    case = S.scenario_expiry()
    assert case.expired_edge.stage == "expired"
    assert case.expired_edge.detail["valid_until"] == "2026-11-30"
    assert case.boundary_edge.stage == "ok"        # valid on the expiry date itself
    assert case.fresh_edge.stage == "ok"
    assert case.result.best.assignments[0].ruler_id == "尺己"
    diag = case.world.board.diagnose_order(case.orders[0], case.profiles, AS_OF)
    stages = {c["ruler_id"]: c["stage"] for c in diag}
    assert stages == {"尺戊": "expired", "尺己": "ok"}


# --------------------------------------------------------------------------
# 9. Route A: five repeated window changes
# --------------------------------------------------------------------------
def test_five_window_changes_sequence_and_sealed_identity():
    case = S.scenario_five_changes_route_a()
    assert [s.version for s in case.steps] == [1, 2, 3, 4, 5]
    assert [s.window_text for s in case.steps] == ["[4, 6]", "[4, 5]", "[5, 7]", "[3, 7]", "[4, 6]"]
    assert [s.verdict_fits for s in case.steps] == [True, False, False, True, True]
    assert [s.verdict_status for s in case.steps] == [
        "within", "above_upper", "below_lower", "within", "within"]
    assert [s.accepted for s in case.steps] == [1, 0, 0, 1, 1]
    assert [s.best_order for s in case.steps] == [
        "WO-JIA-EARLY", None, None, "WO-JIA-EARLY", "WO-JIA-EARLY"]
    # every change is actually issued and identity-confirmed
    for st in case.steps:
        assert st.acceptance["issued"] is True
        assert st.acceptance["identity_confirmed"] is True
        assert st.acceptance["issuer_id"] == "DISPATCH-DESK"
    materials_used = {st.material_id for st in case.steps}
    assert materials_used == {MAT_DISPATCH_LEAD, MAT_DISPATCH_TAPE}  # materials may vary
    assert case.final_issue.issued
    # the book's own acceptance report agrees
    report = case.book.acceptance_report()
    assert len(report) == 5 and all(r["tag_valid"] for r in report)


def test_five_changes_offline_recheck_matches_and_envelopes_verify():
    case = S.scenario_five_changes_route_a()
    env = case.chart_issuance.envelope
    confirmed, ok, problems = case.world.office.verify_chart_envelope(env)
    assert confirmed.issuer_id == "CAL-OFFICE-01" and ok, problems
    for st in case.steps:
        win = next(n.window for n in case.book.notices if n.version == st.version)
        assert case.chart_issuance.chart.evaluate(win).fits == st.verdict_fits
        acc = accept_envelope(case.world.registry,
                              next(n.envelope for n in case.book.notices if n.version == st.version))
        assert acc.ok


# --------------------------------------------------------------------------
# 10. Route B: inquiries release only verdicts; changes require re-asking
# --------------------------------------------------------------------------
def test_five_inquiries_five_fresh_verdicts_and_detail_protected():
    case = S.scenario_five_inquiries_route_b()
    assert case.verdicts == [
        "within_verified_range", "outside_range", "outside_range",
        "within_verified_range", "within_verified_range"]
    assert len(case.inquiries) == 5
    assert len(case.issuances) == 5
    testimony_ids = [t.testimony.testimony_id for t in case.issuances]
    assert len(set(testimony_ids)) == 5  # a changed window is a fresh inquiry
    for iss in case.issuances:
        conf = case.world.registry.verify(iss.envelope)
        assert conf.issuer_id == "CAL-OFFICE-01"
        payload = iss.envelope.payload
        # only named range testimony: no retest detail leaves the office
        assert "readings" not in payload and "loo" not in payload
        assert "leave_outs" not in payload and "min_endpoint" not in payload
        assert payload["verdict"] in {"within_verified_range", "outside_range"}
    # appointments are managed by the dispatch desk book
    assert all(a.status == "done" and a.inquiry_id for a in case.appointments.appointments.values())
    # the first (old-material) testimony is re-verified with its then material
    assert case.old_reverify.material_id == MAT_TESTIMONY_OLD
    assert case.old_reverify.issuer_id == "CAL-OFFICE-01"
    # later testimonies use the rotated new seal
    assert case.issuances[4].confirmed.material_id == MAT_TESTIMONY_NEW


def test_multi_ruler_inquiry_with_different_ranges():
    case = S.scenario_five_inquiries_route_b()
    by_ruler = {t.testimony.ruler_id: t.testimony.verdict for t in case.multi_issuances}
    assert by_ruler == {"尺乙": "within_verified_range", "尺丙": "within_verified_range"}
    for iss in case.multi_issuances:
        assert "readings" not in iss.envelope.payload


def test_route_b_outside_verdict_for_big_ten():
    world = build_world()
    specs = S.JIA_BIG10_SPECS
    world.office.new_round("R", "尺甲", "ZJ", signed_readings(world, specs))
    world.office.issue_chart("R", material_id=MAT_CHART, project_id=PROJECT,
                             issued_at="2026-11-28T10:00:00+08:00", chart_id="C1")
    inq = Inquiry("INQ-BIG10", "客户", "2026-12-01T12:00:00+08:00",
                  [InquiryItem("Q1", "尺甲", W46)])
    batch = world.office.answer_inquiry(inq, material_id=MAT_TESTIMONY_NEW,
                                        issued_at="2026-12-01T12:05:00+08:00")
    assert batch[0].testimony.verdict == "outside_range"
    assert batch[0].testimony.verdict_zh() == "区外"


# --------------------------------------------------------------------------
# 11. Ratification: big reading belongs to another ruler -> new identity
# --------------------------------------------------------------------------
def test_ratification_deed_issued_under_confirmed_other_identity():
    rat = S.scenario_ratification()
    assert rat.deed_confirmed.issuer_id == "RATIFY-BOARD-01"
    assert rat.deed_confirmed.material_id == MAT_RATIFY
    acc = accept_envelope(rat.world.registry, rat.deed_envelope,
                         expected_issuer="RATIFY-BOARD-01")
    assert acc.ok
    p = rat.deed_envelope.payload
    assert p["target_record_id"] == "JIA-R3"
    assert p["registered_ruler"] == "尺甲" and p["ratified_ruler"] == "尺乙"


def test_ratification_redoes_under_new_identities_and_moves_record():
    rat = S.scenario_ratification()
    # 甲's redo is a brand-new identity/cert, explicitly superseding the old
    assert rat.jia_redo_chart.chart.chart_id == "CHART-JIA-REDO-V2"
    assert rat.jia_redo_chart.chart.identity_id != rat.old_jia_chart.chart.identity_id
    assert rat.jia_redo_chart.chart.supersedes == "CHART-JIA-001"
    assert rat.jia_redo_chart.confirmed.material_id == MAT_CAL_REDO
    # 乙's new round absorbs the ratified record (same source id, no dup)
    a = rat.yi_new_analysis
    assert a.n == 4
    assert a.max_mean == Fraction(28, 3)
    assert a.max_endpoint.record_ids == ("JIA-R3",)  # excluding the transferred 8
    assert a.min_mean == Fraction(26, 3)
    assert a.min_endpoint.record_ids == ("YI-R3",)
    assert rat.yi_new_chart.chart.supersedes == "CHART-YI-001"
    # the transferred reading still carries its own valid verification tag
    assert rat.world.guard.verify(rat.transferred_reading)


def test_old_certificates_and_old_order_reverify_with_then_materials():
    rat = S.scenario_ratification()
    assert rat.old_chart_reverify.material_id == MAT_CHART
    assert rat.old_chart_reverify.issuer_id == "CAL-OFFICE-01"
    assert rat.old_order_reverify.issuer_id == "DISPATCH-DESK"
    assert rat.old_order_issue.issued
    # every issuance in the shared ledger has a verifiable snapshot
    for rec in rat.world.ledger.records:
        conf = rec.reverify()
        assert conf.issuer_id == rec.envelope.issuer_id


def test_ratification_event_uses_material_distinct_from_chart_seal():
    rat = S.scenario_ratification()
    assert MAT_RATIFY != MAT_CHART
    used = {r.envelope.material_id for r in rat.world.ledger.records}
    assert MAT_RATIFY in used and MAT_CHART in used and MAT_DISPATCH_LEAD in used


# --------------------------------------------------------------------------
# 12. Closed-round reopen
# --------------------------------------------------------------------------
def test_closed_round_refuses_appends_and_new_charts():
    ro = S.scenario_reopen()
    assert "closed" in ro.closed_add_error
    assert "closed" in ro.closed_chart_error


def test_forged_reopen_order_is_rejected_and_round_stays_closed():
    ro = S.scenario_reopen()
    assert ro.forged_error.startswith("SealError")
    # The scenario already applied the VALID reopen afterwards; build a fresh
    # closed world to prove the forged order alone cannot reopen.
    world = build_world()
    readings = signed_readings(world, S.DING_SPECS)
    world.office.new_round("ROUND-D", "尺丁", "ZJ", readings)
    world.office.issue_chart("ROUND-D", material_id=MAT_CHART, project_id=PROJECT,
                             issued_at="2026-11-25T15:10:00+08:00", chart_id="C1")
    world.office.close_round("ROUND-D", material_id=MAT_CLOSE,
                             issued_at="2026-11-26T17:00:00+08:00", closure_id="CL1")
    forged = ro.forged_env  # targets ROUND-DING-CLOSED with a bad tag anyway
    with Raises(Exception):
        world.office.reopen_round("ROUND-D", forged)
    assert world.office.rounds["ROUND-D"].status == "closed"


def test_valid_reopen_identity_confirmed_under_archive_material():
    ro = S.scenario_reopen()
    assert ro.reopen_confirmed.issuer_id == "CAL-ARCHIVE-01"
    assert ro.reopen_confirmed.material_id == MAT_REOPEN
    assert ro.reopened_round.status == "reopened"
    assert ro.reopen_reverify.material_id == MAT_REOPEN
    # closure certificate still verifies under its original close material
    assert ro.closure_reverify.issuer_id == "CAL-OFFICE-01"
    assert ro.closure_reverify.material_id == MAT_CLOSE
    assert MAT_REOPEN != MAT_CLOSE


def test_reopened_round_extends_and_reissues_checkable_chart():
    ro = S.scenario_reopen()
    nc = ro.new_chart
    assert nc.chart.chart_id == "CHART-DING-V2"
    assert nc.chart.identity_id != ro.chart_issuance.chart.identity_id
    assert nc.consistency_ok and nc.consistency_problems == []
    a = nc.chart.analysis
    assert a.n == 4
    assert a.min_mean == Fraction(16, 3) and a.min_endpoint.record_ids == ("DING-R3",)
    assert a.max_mean == 6 and set(a.max_endpoint.record_ids) == {"DING-R1", "DING-R2"}


def test_reopen_order_for_other_round_is_rejected():
    world = build_world()
    readings = signed_readings(world, S.DING_SPECS)
    world.office.new_round("ROUND-A", "尺丁", "ZJ", readings)
    world.office.new_round("ROUND-B", "尺丁2", "ZJ2", readings)
    world.office.issue_chart("ROUND-A", material_id=MAT_CHART, project_id=PROJECT,
                             issued_at="t", chart_id="CA")
    world.office.close_round("ROUND-A", material_id=MAT_CLOSE, issued_at="t", closure_id="CLA")
    env = world.registry.issue(
        kind="reopen_order", artifact_id="REOPEN-B", issuer_id="CAL-ARCHIVE-01",
        material_id=MAT_REOPEN, payload={"kind": "round_reopen", "round_id": "ROUND-B"},
        issued_at="t",
    )
    with Raises(Exception):
        world.office.reopen_round("ROUND-A", env)


# --------------------------------------------------------------------------
# 13. Serialization / offline artifacts
# --------------------------------------------------------------------------
def test_all_key_artifacts_serialize_to_json():
    main = S.scenario_main_assignment()
    json.dumps(main.result.as_dict(), ensure_ascii=False)
    json.dumps(main.issue.as_dict(), ensure_ascii=False)
    json.dumps(main.chart_issuance.envelope.as_dict(), ensure_ascii=False)
    five = S.scenario_five_changes_route_a()
    json.dumps([n.envelope.as_dict() for n in five.book.notices], ensure_ascii=False)
    rat = S.scenario_ratification()
    json.dumps(rat.deed_envelope.as_dict(), ensure_ascii=False)
    ro = S.scenario_reopen()
    json.dumps(ro.reopen_env.as_dict(), ensure_ascii=False)
    b = S.scenario_five_inquiries_route_b()
    json.dumps([i.envelope.as_dict() for i in b.issuances], ensure_ascii=False)


def test_dispatch_result_dict_is_audit_complete():
    case = S.scenario_external_lock()
    d = case.result_after.as_dict()
    assert d["max_accepted"] == 0
    assert d["best"]["plan_id"] == "PLAN-BEST"
    assert d["deferred"][0]["checks"]
    # edge matrix carries every order x ruler status
    assert set(d["edge_matrix"]) == {"WO-JIA-EARLY", "WO-YI-LATE"}
    assert set(d["edge_matrix"]["WO-JIA-EARLY"]) == {"尺甲"}


# --------------------------------------------------------------------------
# 14. End-to-end acceptance report: the three event groups, own materials
# --------------------------------------------------------------------------
def test_three_acceptance_event_groups_all_issued_and_confirmed():
    five = S.scenario_five_changes_route_a()
    rat = S.scenario_ratification()
    ro = S.scenario_reopen()
    # Group 1: five window changes -- dispatch identity, two dispatch materials
    win_accept = [accept_envelope(five.world.registry, n.envelope) for n in five.book.notices]
    assert all(a.ok and a.report["issuer_id"] == "DISPATCH-DESK" for a in win_accept)
    # Group 2: ratification -- committee identity, its own material
    rat_acc = accept_envelope(rat.world.registry, rat.deed_envelope)
    assert rat_acc.ok and rat_acc.report["issuer_id"] == "RATIFY-BOARD-01"
    # Group 3: reopen -- archive identity, its own material; closure older seal
    re_acc = accept_envelope(ro.world.registry, ro.reopen_env)
    assert re_acc.ok and re_acc.report["issuer_id"] == "CAL-ARCHIVE-01"
    # The groups are allowed to use different sealing materials.
    group_materials = {
        "windows": {n.envelope.material_id for n in five.book.notices},
        "ratification": {rat.deed_envelope.material_id},
        "reopen": {ro.reopen_env.material_id, ro.closure_record.envelope.material_id},
    }
    assert MAT_RATIFY in group_materials["ratification"]
    assert MAT_REOPEN in group_materials["reopen"] and MAT_CLOSE in group_materials["reopen"]
    assert group_materials["windows"] <= {MAT_DISPATCH_LEAD, MAT_DISPATCH_TAPE}
    assert not (group_materials["windows"] & group_materials["ratification"])

"""Assembled exercises and answer sheets for the ruler leave-one-out station.

Each function builds a fresh fictional world (seal registry + issuance ledger +
reading seal + calibration office + dispatch desk) and runs one required
case.  The self-checking test suite and ``ruler_demo.py`` both consume these.

Covered cases
-------------
* :func:`scenario_main_assignment` -- 尺甲 [4,4,8] -> LOO 4 (exclude the 8)
  / 6 (exclude one 4); closed window [4,6] on both orders; the earlier 甲
  work order is assigned 尺甲 and the plan is actually sealed.
* :func:`scenario_big_ten` -- the big record changed to 10 -> max LOO 7;
  neither order may use 甲.
* :func:`scenario_external_lock` -- restored data but 甲 is first locked to
  an external station; the previous plan is refused on issue.
* :func:`scenario_two_rulers_range_instance` -- 尺乙/尺丙 fit different
  ranges; correct matching serves two orders; misplacing one ruler (locked at
  the wrong post) leaves only one order accepted.
* :func:`scenario_six_repeats` -- six repeats with one large record.
* :func:`scenario_duplicate_import` -- re-importing the same original
  measurement does not grow the sample.
* :func:`scenario_under_three` -- fewer than three verifiable readings is a
  gate failure (also a tampered record).
* :func:`scenario_five_changes_route_a` -- five sealed window revisions,
  offline re-comparison and re-planning (route A).
* :func:`scenario_five_inquiries_route_b` -- the same five changes answered
  by five fresh range-only inquiries with appointments (route B), plus a
  multi-ruler inquiry and old-testimony re-verification.
* :func:`scenario_ratification` -- the big reading is ratified to belong to
  another ruler; the deed is issued under a different seal identity; the
  comparison is redone under new identities; old certificates re-verify with
  their then materials.
* :func:`scenario_reopen` -- a closed round is reopened only by a verified
  issued order (its own sealing material), then extended and re-charted; the
  closure still verifies with its original material.
* :func:`scenario_expiry` -- long-storage auto-expiry removes a ruler.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .dispatch import (
    Assignment,
    Dispatcher,
    Lock,
    Plan,
    RulerProfile,
    WorkOrder,
)
from .inquiry import AppointmentBook, Inquiry, InquiryItem
from .loo import LooChart, compute_loo
from .office import CalibrationOffice, ChartIssuance, TestimonyIssuance
from .readings import Reading, ReadingSeal, RoundGateError
from .seals import IssuanceLedger, SealMaterial, SealRegistry, SealedEnvelope
from .windows import Window, WindowChangeBook

AS_OF = "2026-12-01"
PROJECT = "PROJ-RULER-WINDOW-2026Q4"
PROJECT_CONTROL = {
    "accuracy_class": "模拟准确度级 A（虚构）",
    "control_rule": "留一极端图由检定方按项目控准；封签 payload 不得改算",
    "min_verified_readings": 3,
}

# Sealing material ids -- the three acceptance event groups deliberately use
# different materials/identities; individual scenarios may rotate further.
MAT_CHART = "SEAL-CAL-WAX-01"
MAT_CAL_REDO = "SEAL-CAL-TAPE-02"
MAT_DISPATCH_LEAD = "SEAL-DISP-LEAD-01"
MAT_DISPATCH_TAPE = "SEAL-DISP-TAPE-02"
MAT_RATIFY = "SEAL-RATIFY-BOARD-01"
MAT_CLOSE = "SEAL-CLOSE-SEAL-01"
MAT_REOPEN = "SEAL-REOPEN-ARCHIVE-01"
MAT_TESTIMONY_OLD = "SEAL-TESTIMONY-OLD-01"
MAT_TESTIMONY_NEW = "SEAL-TESTIMONY-NEW-02"

W46 = Window.parse("WIN-4-6", 4, 6, process_id="PROC-MAIN", label="四到六（闭）")
W24 = Window.parse("WIN-2-4", 2, 4, process_id="PROC-LOW", label="二到四（闭）")
W8_10 = Window.parse("WIN-8-10", 8, 10, process_id="PROC-HIGH", label="八到十（闭）")
W57 = Window.parse("WIN-5-7", 5, 7, process_id="PROC-EXP", label="五到七（闭）")

# The canonical 尺甲 three actuals: two distinct 4 records and one large 8.
# Tuple: (record_id, value, source_id, seq, taken_at)
JIA_SPECS: List[Tuple[str, Any, str, int, str]] = [
    ("JIA-R1", 4, "ORIG-JIA-001", 1, "2026-11-28T09:05:00+08:00"),
    ("JIA-R2", 4, "ORIG-JIA-002", 2, "2026-11-28T09:07:00+08:00"),
    ("JIA-R3", 8, "ORIG-JIA-003", 3, "2026-11-28T09:09:00+08:00"),
]
JIA_BIG10_SPECS = [
    ("JIA-R1", 4, "ORIG-JIA-001", 1, "2026-11-28T09:05:00+08:00"),
    ("JIA-R2", 4, "ORIG-JIA-002", 2, "2026-11-28T09:07:00+08:00"),
    ("JIA-R3", 10, "ORIG-JIA-003", 3, "2026-11-28T09:09:00+08:00"),
]
YI_LOW_SPECS = [
    ("YI-LOW-R1", 2, "ORIG-YILOW-001", 1, "2026-11-28T10:01:00+08:00"),
    ("YI-LOW-R2", 3, "ORIG-YILOW-002", 2, "2026-11-28T10:03:00+08:00"),
    ("YI-LOW-R3", 4, "ORIG-YILOW-003", 3, "2026-11-28T10:05:00+08:00"),
]
BING_HIGH_SPECS = [
    ("BING-HIGH-R1", 8, "ORIG-BINGHIGH-001", 1, "2026-11-28T10:11:00+08:00"),
    ("BING-HIGH-R2", 9, "ORIG-BINGHIGH-002", 2, "2026-11-28T10:13:00+08:00"),
    ("BING-HIGH-R3", 10, "ORIG-BINGHIGH-003", 3, "2026-11-28T10:15:00+08:00"),
]
YI_ORIG_SPECS = [
    ("YI-R1", 9, "ORIG-YI-001", 1, "2026-11-27T14:00:00+08:00"),
    ("YI-R2", 9, "ORIG-YI-002", 2, "2026-11-27T14:02:00+08:00"),
    ("YI-R3", 10, "ORIG-YI-003", 3, "2026-11-27T14:04:00+08:00"),
]
JIA_REDO_SPECS = [
    ("JIA-REDO-R1", 4, "ORIG-JIA-REDO-001", 1, "2026-12-01T11:30:00+08:00"),
    ("JIA-REDO-R2", 5, "ORIG-JIA-REDO-002", 2, "2026-12-01T11:32:00+08:00"),
    ("JIA-REDO-R3", 6, "ORIG-JIA-REDO-003", 3, "2026-12-01T11:34:00+08:00"),
]
DING_SPECS = [
    ("DING-R1", 5, "ORIG-DING-001", 1, "2026-11-25T15:00:00+08:00"),
    ("DING-R2", 5, "ORIG-DING-002", 2, "2026-11-25T15:02:00+08:00"),
    ("DING-R3", 7, "ORIG-DING-003", 3, "2026-11-25T15:04:00+08:00"),
]
DING_EXTRA = ("DING-R4", 6, "ORIG-DING-004", 4, "2026-12-01T08:40:00+08:00")
WUJI_SPECS = [
    ("WU-R1", 5, "ORIG-WU-001", 1, "2026-11-20T09:00:00+08:00"),
    ("WU-R2", 6, "ORIG-WU-002", 2, "2026-11-20T09:02:00+08:00"),
    ("WU-R3", 7, "ORIG-WU-003", 3, "2026-11-20T09:04:00+08:00"),
]


# --------------------------------------------------------------------------
# World assembly
# --------------------------------------------------------------------------
@dataclass
class World:
    registry: SealRegistry
    ledger: IssuanceLedger
    guard: ReadingSeal
    office: CalibrationOffice
    board: Dispatcher
    materials: Dict[str, SealMaterial]


def build_world() -> World:
    registry = SealRegistry()
    material_defs = [
        SealMaterial(MAT_CHART, "wax-seal", "CAL-OFFICE-01", b"cal-chart-wax-key-01", "检定处火漆"),
        SealMaterial(MAT_CAL_REDO, "tamper-tape", "CAL-OFFICE-01", b"cal-redo-tape-key-02", "检定处重办密封签"),
        SealMaterial(MAT_DISPATCH_LEAD, "lead-seal", "DISPATCH-DESK", b"dispatch-lead-key-01", "调度台铅封"),
        SealMaterial(MAT_DISPATCH_TAPE, "tamper-tape", "DISPATCH-DESK", b"dispatch-tape-key-02", "调度台改窗密封签"),
        SealMaterial(MAT_RATIFY, "ratification-seal", "RATIFY-BOARD-01", b"ratify-deed-key-01", "追认委员会印"),
        SealMaterial(MAT_CLOSE, "closure-seal", "CAL-OFFICE-01", b"close-cert-key-01", "轮次结册封签"),
        SealMaterial(MAT_REOPEN, "reopen-seal", "CAL-ARCHIVE-01", b"reopen-order-key-01", "档案重开令铅封"),
        SealMaterial(MAT_TESTIMONY_OLD, "testimony-seal", "CAL-OFFICE-01", b"testimony-old-key-01", "检定证词旧印"),
        SealMaterial(MAT_TESTIMONY_NEW, "testimony-seal", "CAL-OFFICE-01", b"testimony-new-key-02", "检定证词新印"),
    ]
    materials = {m.material_id: registry.register(m) for m in material_defs}
    ledger = IssuanceLedger()
    guard = ReadingSeal(key=b"reading-line-hmac-key-0001", material_id="READING-LINE")
    office = CalibrationOffice(registry=registry, ledger=ledger, reading_guard=guard,
                               office_id="CAL-OFFICE-01")
    office.register_project(PROJECT, PROJECT_CONTROL)
    board = Dispatcher(registry=registry, ledger=ledger, issuer_id="DISPATCH-DESK")
    return World(registry, ledger, guard, office, board, materials)


def signed_readings(world: World, specs: List[tuple]) -> List[Reading]:
    return [
        world.guard.sign(rid, value, source_id=src, seq=seq, taken_at=at)
        for rid, value, src, seq, at in specs
    ]


def plain_analysis(specs: List[tuple], ruler_id: str = "尺甲", round_id: str = "PLAIN"):
    readings = [
        Reading.make(rid, value, source_id=src, seq=seq, taken_at=at)
        for rid, value, src, seq, at in specs
    ]
    return compute_loo(readings, ruler_id=ruler_id, round_id=round_id)


def two_orders(window: Window = W46, early_id: str = "WO-JIA-EARLY",
               early_title: str = "较早·甲工单", late_id: str = "WO-YI-LATE",
               late_title: str = "较晚·乙工单", segment: str = "SEG-AM"
               ) -> List[WorkOrder]:
    return [
        WorkOrder(early_id, early_title, "2026-12-01T08:00:00+08:00", window, segment),
        WorkOrder(late_id, late_title, "2026-12-01T09:00:00+08:00", window, segment),
    ]


def jia_profile(chart: LooChart, valid_until: Optional[str] = "2027-05-31") -> RulerProfile:
    return RulerProfile("尺甲", chart, valid_until=valid_until, note="同一治具 ZJ-甲-01 已校复测")


# --------------------------------------------------------------------------
# 1. Canonical 尺甲 [4,4,8] -> assign to earlier order
# --------------------------------------------------------------------------
@dataclass
class MainCase:
    world: World
    chart_issuance: ChartIssuance
    orders: List[WorkOrder]
    profiles: Dict[str, RulerProfile]
    result: Any
    issue: Any


def scenario_main_assignment() -> MainCase:
    world = build_world()
    readings = signed_readings(world, JIA_SPECS)
    world.office.new_round("ROUND-JIA-MAIN", "尺甲", "治具ZJ-甲-01", readings)
    ci = world.office.issue_chart(
        "ROUND-JIA-MAIN", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:00:00+08:00", chart_id="CHART-JIA-001",
        identity_id="CAL-ID::尺甲::ROUND-JIA-MAIN::v1", revision="v1",
    )
    orders = two_orders()
    profiles = {"尺甲": jia_profile(ci.chart)}
    result = world.board.plan(orders, profiles, as_of=AS_OF)
    issue = world.board.issue_plan_with_profiles(
        result.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:30:00+08:00",
    )
    return MainCase(world, ci, orders, profiles, result, issue)


# --------------------------------------------------------------------------
# 2. Big reading changed to 10 -> max 7 -> neither order may use 甲
# --------------------------------------------------------------------------
@dataclass
class BigTenCase:
    world: World
    chart_issuance: ChartIssuance
    orders: List[WorkOrder]
    profiles: Dict[str, RulerProfile]
    result: Any
    empty_issue: Any


def scenario_big_ten() -> BigTenCase:
    world = build_world()
    readings = signed_readings(world, JIA_BIG10_SPECS)
    world.office.new_round("ROUND-JIA-BIG10", "尺甲", "治具ZJ-甲-01", readings)
    ci = world.office.issue_chart(
        "ROUND-JIA-BIG10", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:05:00+08:00", chart_id="CHART-JIA-BIG10",
        identity_id="CAL-ID::尺甲::ROUND-JIA-BIG10::v1", revision="v1",
    )
    orders = two_orders()
    profiles = {"尺甲": jia_profile(ci.chart)}
    result = world.board.plan(orders, profiles, as_of=AS_OF)
    empty_issue = world.board.issue_plan_with_profiles(
        result.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:30:00+08:00",
    )
    return BigTenCase(world, ci, orders, profiles, result, empty_issue)


# --------------------------------------------------------------------------
# 3. Restored data + external-station lock -> the current plan must not issue
# --------------------------------------------------------------------------
@dataclass
class ExternalLockCase:
    world: World
    chart_issuance: ChartIssuance
    orders: List[WorkOrder]
    profiles: Dict[str, RulerProfile]
    result_before: Any
    lock: Lock
    stale_issue: Any
    result_after: Any


def scenario_external_lock() -> ExternalLockCase:
    world = build_world()
    readings = signed_readings(world, JIA_SPECS)  # restored original [4,4,8]
    world.office.new_round("ROUND-JIA-RESTORED", "尺甲", "治具ZJ-甲-01", readings)
    ci = world.office.issue_chart(
        "ROUND-JIA-RESTORED", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:10:00+08:00", chart_id="CHART-JIA-RESTORED",
        identity_id="CAL-ID::尺甲::ROUND-JIA-RESTORED::v1", revision="v1",
    )
    orders = two_orders()
    profiles = {"尺甲": jia_profile(ci.chart)}
    result_before = world.board.plan(orders, profiles, as_of=AS_OF)

    # The workshop locks 尺甲 to an external station BEFORE the plan is issued.
    lock = Lock(
        lock_id="LK-EXT-01", ruler_id="尺甲", post="外来工位-X3",
        holder="外来工位班组", segment="SEG-AM",
        locked_at="2026-12-01T07:30:00+08:00",
        note="车间先锁甲给外来工位",
    )
    world.board.add_lock(lock)
    stale_issue = world.board.issue_plan_with_profiles(
        result_before.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:30:00+08:00",
    )
    result_after = world.board.plan(orders, profiles, as_of=AS_OF)
    return ExternalLockCase(world, ci, orders, profiles, result_before, lock,
                            stale_issue, result_after)


# --------------------------------------------------------------------------
# 4. Two more rulers fitting different ranges; misplace one -> only one order
# --------------------------------------------------------------------------
@dataclass
class RangeInstanceCase:
    world: World
    yi_issuance: ChartIssuance
    bing_issuance: ChartIssuance
    orders: List[WorkOrder]
    profiles: Dict[str, RulerProfile]
    result: Any
    issue: Any
    wrong_edge_high_to_yi: Any
    wrong_edge_low_to_bing: Any
    misplaced_lock: Lock
    misplaced_result: Any
    misplaced_issue: Any
    manual_wrong_issue: Any


def scenario_two_rulers_range_instance() -> RangeInstanceCase:
    world = build_world()
    yi_readings = signed_readings(world, YI_LOW_SPECS)
    bing_readings = signed_readings(world, BING_HIGH_SPECS)
    world.office.new_round("ROUND-YI-LOW", "尺乙", "治具ZJ-乙-01", yi_readings)
    world.office.new_round("ROUND-BING-HIGH", "尺丙", "治具ZJ-丙-01", bing_readings)
    yi_ci = world.office.issue_chart(
        "ROUND-YI-LOW", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:20:00+08:00", chart_id="CHART-YI-LOW",
        identity_id="CAL-ID::尺乙::ROUND-YI-LOW::v1", revision="v1",
    )
    bing_ci = world.office.issue_chart(
        "ROUND-BING-HIGH", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:22:00+08:00", chart_id="CHART-BING-HIGH",
        identity_id="CAL-ID::尺丙::ROUND-BING-HIGH::v1", revision="v1",
    )
    profiles = {
        "尺乙": RulerProfile("尺乙", yi_ci.chart, valid_until="2027-06-01"),
        "尺丙": RulerProfile("尺丙", bing_ci.chart, valid_until="2027-06-01"),
    }
    orders = [
        WorkOrder("WO-LOW", "低段范围工单·早", "2026-12-01T08:00:00+08:00", W24, "SEG-MORNING"),
        WorkOrder("WO-HIGH", "高段范围工单·晚", "2026-12-01T09:00:00+08:00", W8_10, "SEG-MORNING"),
    ]
    result = world.board.plan(orders, profiles, as_of=AS_OF)
    issue = world.board.issue_plan_with_profiles(
        result.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:40:00+08:00",
    )
    wrong_high_yi = world.board.check_edge(orders[1], profiles["尺乙"], AS_OF)
    wrong_low_bing = world.board.check_edge(orders[0], profiles["尺丙"], AS_OF)
    # A manual attempt to issue the wrong-range pairing WO-HIGH -> 尺乙 is
    # refused with the endpoint evidence -- before any lock is involved.
    manual_wrong = world.board.issue_manual_assignment(
        orders[1], profiles["尺乙"], AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:50:00+08:00",
    )

    # 错放一把：尺乙被放到/锁在高段岗位 -> 低段工单无尺可领，只成一单。
    mis_lock = Lock(
        lock_id="LK-MISPLACE-YI", ruler_id="尺乙", post="高段岗位-7号",
        holder="高段班组（错放）", segment="SEG-MORNING",
        locked_at="2026-12-01T07:40:00+08:00",
        note="尺乙错放至高段岗位并被锁",
    )
    world.board.add_lock(mis_lock)
    mis_result = world.board.plan(orders, profiles, as_of=AS_OF)
    mis_issue = world.board.issue_plan_with_profiles(
        mis_result.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:45:00+08:00",
    )
    return RangeInstanceCase(
        world, yi_ci, bing_ci, orders, profiles, result, issue,
        wrong_high_yi, wrong_low_bing, mis_lock, mis_result, mis_issue, manual_wrong,
    )


# --------------------------------------------------------------------------
# 5. Six repeats, one unusually large
# --------------------------------------------------------------------------
@dataclass
class SixCase:
    analysis: Any
    chart_issuance: ChartIssuance


def scenario_six_repeats() -> SixCase:
    specs = [
        ("SIX-R1", 4, "ORIG-SIX-001", 1, "2026-11-28T11:00:00+08:00"),
        ("SIX-R2", 4, "ORIG-SIX-002", 2, "2026-11-28T11:01:00+08:00"),
        ("SIX-R3", 4, "ORIG-SIX-003", 3, "2026-11-28T11:02:00+08:00"),
        ("SIX-R4", 4, "ORIG-SIX-004", 4, "2026-11-28T11:03:00+08:00"),
        ("SIX-R5", 4, "ORIG-SIX-005", 5, "2026-11-28T11:04:00+08:00"),
        ("SIX-R6", 8, "ORIG-SIX-006", 6, "2026-11-28T11:05:00+08:00"),
    ]
    analysis = plain_analysis(specs, ruler_id="尺己", round_id="ROUND-SIX")
    world = build_world()
    world.office.new_round("ROUND-SIX", "尺己", "治具ZJ-己-01", signed_readings(world, specs))
    ci = world.office.issue_chart(
        "ROUND-SIX", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T11:10:00+08:00", chart_id="CHART-SIX",
        identity_id="CAL-ID::尺己::ROUND-SIX::v1",
    )
    return SixCase(analysis, ci)


# --------------------------------------------------------------------------
# 6. Duplicate imports of the same original measurement do not grow n
# --------------------------------------------------------------------------
@dataclass
class DuplicateCase:
    unique_count: int
    duplicate_rows: int
    analysis: Any
    reimport_twice_count: int


def scenario_duplicate_import() -> DuplicateCase:
    base = [
        Reading.make("JIA-R1", 4, source_id="ORIG-JIA-001", seq=1),
        Reading.make("JIA-R2", 4, source_id="ORIG-JIA-002", seq=2),
        Reading.make("JIA-R3", 8, source_id="ORIG-JIA-003", seq=3),
    ]
    # Re-import the same original measurement(s) under fresh import row ids.
    reimport_batch = [
        Reading.make("IMPORT-ROW-A", 4, source_id="ORIG-JIA-001", seq=1),
        Reading.make("IMPORT-ROW-B", 4, source_id="ORIG-JIA-001", seq=1),  # same source again
        Reading.make("IMPORT-ROW-C", 8, source_id="ORIG-JIA-003", seq=3),
        Reading.make("IMPORT-ROW-D", 4, source_id="ORIG-JIA-002", seq=2),
    ]
    from .readings import dedupe_readings, merge_imports

    merged, dups = merge_imports(base, reimport_batch)
    analysis = compute_loo(merged, ruler_id="尺甲", round_id="ROUND-DUP")
    # Import the entire canonical triple once more as a separate batch.
    second, _ = merge_imports(merged, base)
    return DuplicateCase(
        unique_count=len(merged),
        duplicate_rows=len(dups),
        analysis=analysis,
        reimport_twice_count=len(second),
    )


# --------------------------------------------------------------------------
# 7. Round below three verifiable readings is refused
# --------------------------------------------------------------------------
@dataclass
class GateCase:
    too_few_error: str
    tampered_error: str


def scenario_under_three() -> GateCase:
    world = build_world()
    two = signed_readings(world, JIA_SPECS[:2])  # only two genuine records
    world.office.new_round("ROUND-TOOFEW", "尺甲", "治具ZJ-甲-01", two)
    try:
        world.office.issue_chart(
            "ROUND-TOOFEW", material_id=MAT_CHART, project_id=PROJECT,
            issued_at="2026-11-28T12:00:00+08:00", chart_id="CHART-TOOFEW",
        )
        too_few = ""
    except RoundGateError as exc:
        too_few = str(exc)

    good_three = signed_readings(world, JIA_SPECS)
    tampered = [
        good_three[0],
        good_three[1],
        Reading(good_three[2].record_id, good_three[2].value, good_three[2].source_id,
                good_three[2].seq, good_three[2].taken_at, tag="0" * 64),
    ]
    world.office.new_round("ROUND-BADREAD", "尺甲", "治具ZJ-甲-01", tampered)
    try:
        world.office.issue_chart(
            "ROUND-BADREAD", material_id=MAT_CHART, project_id=PROJECT,
            issued_at="2026-11-28T12:05:00+08:00", chart_id="CHART-BADREAD",
        )
        tampered_err = ""
    except RoundGateError as exc:
        tampered_err = str(exc)
    return GateCase(too_few_error=too_few, tampered_error=tampered_err)


# --------------------------------------------------------------------------
# 8. Route A: five repeated window changes, offline compare + re-plan
# --------------------------------------------------------------------------
@dataclass
class WindowStep:
    version: int
    notice_id: str
    window_text: str
    changed_at: str
    reason: str
    material_id: str
    verdict_fits: bool
    verdict_status: str
    accepted: int
    best_order: Optional[str]
    best_ruler: Optional[str]
    acceptance: dict
    issue: Any = None


@dataclass
class FiveChangesCase:
    world: World
    book: WindowChangeBook
    chart_issuance: ChartIssuance
    steps: List[WindowStep]
    final_issue: Any


FIVE_REVISIONS = [
    # lo, hi, changed_at, reason, material  -- five sealed window revisions
    (4, 6, "2026-11-29T08:00:00+08:00", "第1次改窗：公布工序闭窗四到六", MAT_DISPATCH_LEAD),
    (4, 5, "2026-11-30T08:00:00+08:00", "第2次改窗：临时收紧上界到五", MAT_DISPATCH_TAPE),
    (5, 7, "2026-12-01T07:00:00+08:00", "第3次改窗：临时收紧下界到五", MAT_DISPATCH_LEAD),
    (3, 7, "2026-12-01T07:30:00+08:00", "第4次改窗：放宽到三到七", MAT_DISPATCH_TAPE),
    (4, 6, "2026-12-01T08:00:00+08:00", "第5次改窗：恢复原窗四到六", MAT_DISPATCH_LEAD),
]


def scenario_five_changes_route_a() -> FiveChangesCase:
    world = build_world()
    readings = signed_readings(world, JIA_SPECS)
    world.office.new_round("ROUND-JIA-FIVE", "尺甲", "治具ZJ-甲-01", readings)
    ci = world.office.issue_chart(
        "ROUND-JIA-FIVE", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:00:00+08:00", chart_id="CHART-JIA-FIVE",
        identity_id="CAL-ID::尺甲::ROUND-JIA-FIVE::v1", revision="v1",
    )
    book = WindowChangeBook("PROC-MAIN", world.registry, world.ledger,
                            issuer_id=world.board.issuer_id)
    profiles = {"尺甲": jia_profile(ci.chart)}
    steps: List[WindowStep] = []
    final_issue = None
    for idx, (lo, hi, at, reason, mat) in enumerate(FIVE_REVISIONS, start=1):
        notice = book.revise(lo=lo, hi=hi, changed_at=at, reason=reason,
                             material_id=mat, window_id="WIN-MAIN-REV")
        orders = two_orders(window=notice.window)
        verdict = ci.chart.evaluate(notice.window)
        result = world.board.plan(orders, profiles, as_of=AS_OF)
        best = result.best
        issue = None
        if best.assignments:
            issue = world.board.issue_plan_with_profiles(
                best, orders, profiles, AS_OF,
                material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:00:00+08:00",
            )
            if idx == 5:
                final_issue = issue
        steps.append(WindowStep(
            version=notice.version, notice_id=notice.notice_id,
            window_text=notice.window.text(), changed_at=at, reason=reason,
            material_id=notice.envelope.material_id,
            verdict_fits=verdict.fits, verdict_status=verdict.status,
            accepted=best.accepted,
            best_order=best.assignments[0].order_id if best.assignments else None,
            best_ruler=best.assignments[0].ruler_id if best.assignments else None,
            acceptance=notice.acceptance(world.registry),
            issue=issue,
        ))
    return FiveChangesCase(world, book, ci, steps, final_issue)


# --------------------------------------------------------------------------
# 9. Route B: five window changes -> five fresh inquiries; appointments
# --------------------------------------------------------------------------
@dataclass
class FiveInquiriesCase:
    world: World
    appointments: AppointmentBook
    inquiries: List[Inquiry]
    issuances: List[TestimonyIssuance]
    verdicts: List[str]
    old_reverify: Any
    multi_issuances: List[TestimonyIssuance]


def scenario_five_inquiries_route_b() -> FiveInquiriesCase:
    world = build_world()
    readings = signed_readings(world, JIA_SPECS)
    world.office.new_round("ROUND-JIA-B", "尺甲", "治具ZJ-甲-01", readings)
    world.office.issue_chart(
        "ROUND-JIA-B", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:00:00+08:00", chart_id="CHART-JIA-B",
        identity_id="CAL-ID::尺甲::ROUND-JIA-B::v1",
    )
    appts = AppointmentBook()
    inquiries: List[Inquiry] = []
    issuances: List[TestimonyIssuance] = []
    verdicts: List[str] = []
    first_tid = None
    for idx, (lo, hi, at, reason, _mat) in enumerate(FIVE_REVISIONS, start=1):
        win = Window.parse(f"WIN-B-V{idx}", lo, hi, process_id="PROC-MAIN")
        appt = appts.book(f"APPT-B-V{idx}", "客户·华东车间",
                          slot=f"2026-12-01T{8 + idx:02d}:00:00+08:00",
                          note=f"第{idx}次改窗后重新询问")
        inq = Inquiry(inquiry_id=f"INQ-B-V{idx}", customer_id="客户·华东车间",
                      created_at=at, items=[InquiryItem(f"REQ-B-{idx}", "尺甲", win)],
                      appointment_id=appt.appointment_id)
        appts.attach_inquiry(appt.appointment_id, inq.inquiry_id)
        # Material rotation: the first three testimonies use the old seal.
        mat = MAT_TESTIMONY_OLD if idx <= 3 else MAT_TESTIMONY_NEW
        batch = world.office.answer_inquiry(inq, material_id=mat,
                                            issued_at=f"2026-12-01T{9 + idx:02d}:00:00+08:00")
        issuances.extend(batch)
        verdicts.append(batch[0].testimony.verdict)
        if idx == 1:
            first_tid = batch[0].testimony.testimony_id
        appts.mark_done(appt.appointment_id)
        inquiries.append(inq)
    old_reverify = world.office.reverify_artifact(first_tid)

    # One inquiry asking about TWO rulers under TWO different ranges.
    yi_r = signed_readings(world, YI_LOW_SPECS)
    bing_r = signed_readings(world, BING_HIGH_SPECS)
    world.office.new_round("ROUND-YI-B", "尺乙", "治具ZJ-乙-01", yi_r)
    world.office.new_round("ROUND-BING-B", "尺丙", "治具ZJ-丙-01", bing_r)
    world.office.issue_chart("ROUND-YI-B", material_id=MAT_CHART, project_id=PROJECT,
                            issued_at="2026-11-28T10:20:00+08:00", chart_id="CHART-YI-B")
    world.office.issue_chart("ROUND-BING-B", material_id=MAT_CHART, project_id=PROJECT,
                             issued_at="2026-11-28T10:22:00+08:00", chart_id="CHART-BING-B")
    multi = Inquiry(
        inquiry_id="INQ-MULTI-1", customer_id="客户·华东车间",
        created_at="2026-12-01T12:00:00+08:00",
        items=[
            InquiryItem("REQ-M-1", "尺乙", W24),
            InquiryItem("REQ-M-2", "尺丙", W8_10),
        ],
    )
    multi_issuances = world.office.answer_inquiry(
        multi, material_id=MAT_TESTIMONY_NEW, issued_at="2026-12-01T12:05:00+08:00")
    return FiveInquiriesCase(world, appts, inquiries, issuances, verdicts,
                             old_reverify, multi_issuances)


# --------------------------------------------------------------------------
# 10. Ratification: the big reading belongs to another ruler -> new identity
# --------------------------------------------------------------------------
@dataclass
class RatificationCase:
    world: World
    old_jia_chart: ChartIssuance
    old_order_issue: Any
    deed_envelope: SealedEnvelope
    deed_record: Any
    deed_confirmed: Any
    old_chart_reverify: Any
    old_order_reverify: Any
    yi_old_chart: ChartIssuance
    jia_redo_chart: ChartIssuance
    yi_new_chart: ChartIssuance
    transferred_reading: Reading
    yi_new_analysis: Any


def scenario_ratification() -> RatificationCase:
    world = build_world()
    # --- The original 甲 certificate (the one the main assignment used) ---
    jia_readings = signed_readings(world, JIA_SPECS)
    big_reading = jia_readings[2]  # JIA-R3 = 8, the record later ratified away
    world.office.new_round("ROUND-JIA-R1", "尺甲", "治具ZJ-甲-01", jia_readings)
    old_jia = world.office.issue_chart(
        "ROUND-JIA-R1", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-28T10:00:00+08:00", chart_id="CHART-JIA-001",
        identity_id="CAL-ID::尺甲::ROUND-JIA-R1::v1", revision="v1",
    )
    orders = two_orders()
    profiles = {"尺甲": jia_profile(old_jia.chart)}
    result = world.board.plan(orders, profiles, as_of=AS_OF)
    old_order_issue = world.board.issue_plan_with_profiles(
        result.best, orders, profiles, AS_OF,
        material_id=MAT_DISPATCH_LEAD, issued_at="2026-12-01T09:30:00+08:00",
    )

    # --- The ratification deed, issued under a DIFFERENT sealed identity ---
    deed_payload = {
        "kind": "attribution_ratification",
        "deed_id": "DEED-RATIFY-JIA-R3",
        "authority": "计量追认委员会",
        "target_record_id": "JIA-R3",
        "target_source_id": "ORIG-JIA-003",
        "value_text": "8",
        "registered_ruler": "尺甲",
        "ratified_ruler": "尺乙",
        "reason": "追认：那份特别大的读数实为尺乙对照实录误挂甲治具",
        "ruling": "量具对照被追认修改，必须以新身份重办；旧出证各用当时材料重验",
        "ratified_at": "2026-12-01T11:00:00+08:00",
    }
    deed_env = world.registry.issue(
        kind="ratification_deed", artifact_id="DEED-RATIFY-JIA-R3",
        issuer_id="RATIFY-BOARD-01", material_id=MAT_RATIFY,
        payload=deed_payload, issued_at="2026-12-01T11:00:00+08:00",
    )
    deed_rec = world.ledger.add(world.registry, deed_env)
    deed_confirmed = world.registry.verify(deed_env)

    # --- 尺乙's original comparison (already has three of its own) --------
    yi_readings = signed_readings(world, YI_ORIG_SPECS)
    world.office.new_round("ROUND-YI-R1", "尺乙", "治具ZJ-乙-01", yi_readings)
    yi_old = world.office.issue_chart(
        "ROUND-YI-R1", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-27T14:10:00+08:00", chart_id="CHART-YI-001",
        identity_id="CAL-ID::尺乙::ROUND-YI-R1::v1", revision="v1",
    )

    # --- Redo 甲 under a NEW identity with a fresh full retest (the two
    #     records left after moving the big one would be below 3) ----------
    jia_redo_readings = signed_readings(world, JIA_REDO_SPECS)
    world.office.new_round("ROUND-JIA-R2", "尺甲", "治具ZJ-甲-01", jia_redo_readings)
    jia_redo = world.office.issue_chart(
        "ROUND-JIA-R2", material_id=MAT_CAL_REDO, project_id=PROJECT,
        issued_at="2026-12-01T11:40:00+08:00", chart_id="CHART-JIA-REDO-V2",
        identity_id="CAL-ID::尺甲::ROUND-JIA-R2::v2-NEW", revision="v2",
        supersedes="CHART-JIA-001",
    )

    # --- 尺乙's new-identity comparison absorbing the ratified record ------
    yi_new_readings = list(yi_readings) + [big_reading]  # same verified 8 record
    world.office.new_round("ROUND-YI-R2", "尺乙", "治具ZJ-乙-01", yi_new_readings)
    yi_new = world.office.issue_chart(
        "ROUND-YI-R2", material_id=MAT_CAL_REDO, project_id=PROJECT,
        issued_at="2026-12-01T11:45:00+08:00", chart_id="CHART-YI-REDO-V2",
        identity_id="CAL-ID::尺乙::ROUND-YI-R2::v2-NEW", revision="v2",
        supersedes="CHART-YI-001",
    )

    # --- Old certificates / old order re-verified with their then materials
    old_chart_reverify = world.office.reverify_artifact("CHART-JIA-001")
    old_order_reverify = world.office.reverify_artifact(old_order_issue.envelope.artifact_id)

    return RatificationCase(
        world=world, old_jia_chart=old_jia, old_order_issue=old_order_issue,
        deed_envelope=deed_env, deed_record=deed_rec, deed_confirmed=deed_confirmed,
        old_chart_reverify=old_chart_reverify, old_order_reverify=old_order_reverify,
        yi_old_chart=yi_old, jia_redo_chart=jia_redo, yi_new_chart=yi_new,
        transferred_reading=big_reading, yi_new_analysis=yi_new.chart.analysis,
    )


# --------------------------------------------------------------------------
# 11. Reopen a closed round record via an issued, confirmed order
# --------------------------------------------------------------------------
@dataclass
class ReopenCase:
    world: World
    chart_issuance: ChartIssuance
    closure_record: Any
    closed_add_error: str
    closed_chart_error: str
    forged_env: SealedEnvelope
    forged_error: str
    reopen_env: SealedEnvelope
    reopen_confirmed: Any
    reopened_round: Any
    new_chart: ChartIssuance
    closure_reverify: Any
    reopen_reverify: Any


def _forged_reopen(world: World, round_id: str) -> SealedEnvelope:
    env = world.registry.issue(
        kind="reopen_order", artifact_id="REOPEN-FORGED",
        issuer_id="CAL-ARCHIVE-01", material_id=MAT_REOPEN,
        payload={"kind": "round_reopen", "round_id": round_id, "reason": "x"},
        issued_at="2026-12-01T08:30:00+08:00",
    )
    # Flip the tag after issuance to simulate a forged/tampered order.
    from dataclasses import replace

    return replace(env, tag="0" * 64)


def scenario_reopen() -> ReopenCase:
    world = build_world()
    readings = signed_readings(world, DING_SPECS)
    world.office.new_round("ROUND-DING-CLOSED", "尺丁", "治具ZJ-丁-01", readings)
    ci = world.office.issue_chart(
        "ROUND-DING-CLOSED", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-25T15:10:00+08:00", chart_id="CHART-DING-01",
        identity_id="CAL-ID::尺丁::ROUND-DING-CLOSED::v1", revision="v1",
    )
    closure = world.office.close_round(
        "ROUND-DING-CLOSED", material_id=MAT_CLOSE,
        issued_at="2026-11-26T17:00:00+08:00", closure_id="CLOSE-DING-01",
    )

    try:
        world.office.add_reading(
            "ROUND-DING-CLOSED",
            world.guard.sign(*DING_EXTRA[:4], taken_at=DING_EXTRA[4]),
        )
        closed_add_err = ""
    except RoundGateError as exc:
        closed_add_err = str(exc)
    try:
        world.office.issue_chart(
            "ROUND-DING-CLOSED", material_id=MAT_CHART, project_id=PROJECT,
            issued_at="2026-11-26T17:05:00+08:00", chart_id="CHART-DING-AGAIN",
        )
        closed_chart_err = ""
    except RoundGateError as exc:
        closed_chart_err = str(exc)

    forged = _forged_reopen(world, "ROUND-DING-CLOSED")
    try:
        world.registry.verify(forged)
        forged_err = ""
    except Exception as exc:  # noqa: BLE001
        forged_err = f"{type(exc).__name__}: {exc}"

    reopen_payload = {
        "kind": "round_reopen",
        "round_id": "ROUND-DING-CLOSED",
        "authority": "CAL-ARCHIVE-01",
        "reason": "一轮已结记录重开：补入一份复核读数后重办留一图",
        "reopened_at": "2026-12-01T08:30:00+08:00",
    }
    reopen_env = world.registry.issue(
        kind="reopen_order", artifact_id="REOPEN-DING-01",
        issuer_id="CAL-ARCHIVE-01", material_id=MAT_REOPEN,
        payload=reopen_payload, issued_at="2026-12-01T08:30:00+08:00",
    )
    world.ledger.add(world.registry, reopen_env)
    reopen_confirmed = world.registry.verify(reopen_env)
    rnd = world.office.reopen_round("ROUND-DING-CLOSED", reopen_env)

    extra = world.guard.sign(DING_EXTRA[0], DING_EXTRA[1], source_id=DING_EXTRA[2],
                             seq=DING_EXTRA[3], taken_at=DING_EXTRA[4])
    world.office.add_reading("ROUND-DING-CLOSED", extra)
    new_chart = world.office.issue_chart(
        "ROUND-DING-CLOSED", material_id=MAT_CAL_REDO, project_id=PROJECT,
        issued_at="2026-12-01T08:50:00+08:00", chart_id="CHART-DING-V2",
        identity_id="CAL-ID::尺丁::ROUND-DING-CLOSED::v2-REOPEN", revision="v2",
        supersedes="CHART-DING-01",
    )
    closure_reverify = closure.reverify()
    reopen_reverify = world.office.reverify_artifact("REOPEN-DING-01")
    return ReopenCase(
        world=world, chart_issuance=ci, closure_record=closure,
        closed_add_error=closed_add_err, closed_chart_error=closed_chart_err,
        forged_env=forged, forged_error=forged_err, reopen_env=reopen_env,
        reopen_confirmed=reopen_confirmed, reopened_round=rnd,
        new_chart=new_chart, closure_reverify=closure_reverify,
        reopen_reverify=reopen_reverify,
    )


# --------------------------------------------------------------------------
# 12. Long-storage expiry auto-fails a ruler
# --------------------------------------------------------------------------
@dataclass
class ExpiryCase:
    world: World
    orders: List[WorkOrder]
    profiles: Dict[str, RulerProfile]
    result: Any
    expired_edge: Any
    boundary_edge: Any
    fresh_edge: Any


def scenario_expiry() -> ExpiryCase:
    world = build_world()
    wu_readings = signed_readings(world, WUJI_SPECS)
    ji_readings = signed_readings(world, WUJI_SPECS)  # same numbers, distinct ruler
    world.office.new_round("ROUND-WU", "尺戊", "治具ZJ-戊-01", wu_readings)
    world.office.new_round("ROUND-JI", "尺己", "治具ZJ-己-01", ji_readings)
    wu_ci = world.office.issue_chart(
        "ROUND-WU", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-20T09:10:00+08:00", chart_id="CHART-WU",
        identity_id="CAL-ID::尺戊::ROUND-WU::v1",
    )
    ji_ci = world.office.issue_chart(
        "ROUND-JI", material_id=MAT_CHART, project_id=PROJECT,
        issued_at="2026-11-25T09:10:00+08:00", chart_id="CHART-JI",
        identity_id="CAL-ID::尺己::ROUND-JI::v1",
    )
    profiles = {
        "尺戊": RulerProfile("尺戊", wu_ci.chart, valid_until="2026-11-30"),
        "尺己": RulerProfile("尺己", ji_ci.chart, valid_until="2027-12-31"),
    }
    orders = [WorkOrder("WO-EXP", "久置窗口工单", "2026-12-01T08:00:00+08:00", W57, "SEG-AM")]
    result = world.board.plan(orders, profiles, as_of=AS_OF)
    expired_edge = world.board.check_edge(orders[0], profiles["尺戊"], AS_OF)
    boundary_edge = world.board.check_edge(orders[0], profiles["尺戊"], "2026-11-30")
    fresh_edge = world.board.check_edge(orders[0], profiles["尺己"], AS_OF)
    return ExpiryCase(world, orders, profiles, result, expired_edge,
                      boundary_edge, fresh_edge)

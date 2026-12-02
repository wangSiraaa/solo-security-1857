"""End-to-end walkthrough for the ruler leave-one-out station.

Run:  python3 ruler_demo.py
(No third-party dependencies; stdlib only.  The full assertion suite is
``python3 -m tests.run_ruler_tests`` or ``python3 -m tests.run_tests``.)

The script prints every required anchor from the task statement:

* 尺甲 [4, 4, 8] -> LOO means 4 (exclude the big 8) / 6 (exclude a 4),
  closed window [4, 6] -> 尺甲 goes to the earlier 甲 work order;
* the big record changed to 10 -> max 7 -> neither order may use 甲;
* restored data plus an external-station lock on 甲 -> the plan is not issued;
* two further rulers fit different ranges; mis-placing one leaves one order;
* five sealed window changes (route A offline re-compare; route B re-ask);
* the ratification of the big reading to another ruler under a new identity;
* the reopening of a closed round under its own issued seal;
* long-storage expiry.
"""

from __future__ import annotations

import sys
from fractions import Fraction

from rulerstation import scenarios as S
from rulerstation.acceptance import accept_envelope
from rulerstation.readings import fmt_fraction

CHECKS = []


def check(cond: bool, msg: str) -> None:
    CHECKS.append((bool(cond), msg))
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        raise AssertionError(msg)


def hr(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def print_loo(analysis, indent: str = "    ") -> None:
    for leaf in analysis.leaves:
        r = leaf.excluded
        print(f"{indent}删 {r.record_id}（值 {r.value_text()}，原测 {r.source_id}）"
              f" -> 剩余 {analysis.n - 1} 条均值 = {fmt_fraction(leaf.mean)}")
    me, xe = analysis.min_endpoint, analysis.max_endpoint
    print(f"{indent}最小均值 = {fmt_fraction(me.mean)}（端点排除："
          f"{', '.join(f'{r.record_id}={r.value_text()}' for r in me.excluded)}）")
    print(f"{indent}最大均值 = {fmt_fraction(xe.mean)}（端点排除："
          f"{', '.join(f'{r.record_id}={r.value_text()}' for r in xe.excluded)}）")


def main() -> int:
    hr("0. 规则与本演练实现")
    print("  留一检查：同一治具一轮 >=3 条各可核实录；删恰好一份，余者算术平均（Fraction 精确）。")
    print("  重复导入同一原测(source_id)不增样本；两个相等的 4 是两份不同实录。")
    print("  可用判据：留一极端区间 [min,max] 须整体落入工序闭窗 [lo,hi]（边界等号接纳）。")
    print("  调度：一待办领一把尺；同段一尺不两派；先最大化受理工序数，再优先最早开工；")
    print("        同序可返回任一写明序号的可行案；暂缓必可查原观测或锁住尺的段落/岗位。")
    print("  验收：所有改窗/追认/重开均为实发密封信封 + 身份确证；三组允许不同密封材料。")
    print("  路线 A（本演练主完成）：检定处直接出有序复测+可校核留一极端图，车间离线反复对比重排。")
    print("  路线 B（同样实现并演示）：客户只收‘已核范围内/区外’具名证词，改窗须重新询问，调度台管预约。")

    # ------------------------------------------------------------------ 1
    hr("1. 尺甲三次实测 四、四、八 —— 留一均值为 4 或 6")
    a = S.plain_analysis(S.JIA_SPECS)
    for i, (rid, val, src, seq, at) in enumerate(S.JIA_SPECS, 1):
        print(f"    实录#{i} {rid}: 值={val}  原测编号={src}  时间={at}")
    print_loo(a)
    check(a.min_mean == 4 and a.max_mean == 6, "留一极端恰为 4 与 6")
    check(a.min_endpoint.record_ids == ("JIA-R3",), "最小端点排除的是那份特别大的 8（JIA-R3）")
    check(set(a.max_endpoint.record_ids) == {"JIA-R1", "JIA-R2"}, "最大端点排除的是两份 4 中的任一份")
    v = a.evaluate(S.W46)
    check(v.fits, "极端区间 [4,6] 整体落在闭窗 [4,6] 内（边界接纳）")

    # ------------------------------------------------------------------ 2
    hr("2. 两个工序都许四到六：尺甲分给较早甲工单（路线A 实发领定案）")
    main_case = S.scenario_main_assignment()
    ci = main_case.chart_issuance
    print(f"  检定处出图: {ci.chart.chart_id}  身份={ci.chart.identity_id}")
    print(f"  密封材料={ci.envelope.material_id}  签发人确证={ci.confirmed.issuer_id} "
          f"({ci.confirmed.material_kind})  图内重算校核={'通过' if ci.consistency_ok else '失败'}")
    check(ci.consistency_ok, "极端图可由所载有序记录独立重算校核")
    r = main_case.result
    print(f"  调度求解: 最大受理工序数 = {r.max_accepted}；可行最大案 {len(r.all_max_plans)} 个（均带序号）")
    for p in r.all_max_plans:
        for asg in p.assignments:
            print(f"    案 {p.plan_id}: 序号{asg.seq} {asg.order_id}（{asg.order_title}，"
                  f"开工 {asg.start_at[11:16]}） <- 尺 {asg.ruler_id}，窗 {asg.window_text}，"
                  f"留一区间 {asg.interval_text}")
    best = r.best
    check(best.assignments[0].order_id == "WO-JIA-EARLY", "最早开工的甲工单优先领到尺甲")
    check(best.assignments[0].seq == 1, "领定案写明序号 1")
    iss = main_case.issue
    check(iss.issued and iss.confirmed.issuer_id == "DISPATCH-DESK",
          f"领定案已实发并经调度台身份确证（材料 {iss.envelope.material_id}，tag {iss.envelope.tag[:12]}…）")

    # ------------------------------------------------------------------ 3
    hr("3. 只把大读数更成十：最高七，两单均不得用甲")
    bt = S.scenario_big_ten()
    ba = bt.chart_issuance.chart.analysis
    print_loo(ba)
    bv = ba.evaluate(S.W46)
    print(f"  对窗 [4,6] 结论: fits={bv.fits} status={bv.status}；违规: {bv.violations}")
    check(ba.max_mean == 7, "大读数改成 10 后最大留一均值为 7")
    check(not bv.fits and bv.status == "above_upper", "最大端点 7 越过闭窗上界 6")
    print(f"  调度结果: 受理 {bt.result.max_accepted} 单；暂缓 {len(bt.result.deferred)} 笔")
    for d in bt.result.deferred:
        mm = next(c for c in d.checks if c["stage"] == "range_mismatch")
        print(f"    暂缓 {d.order_id}: {d.summary}")
        print(f"      可查原观测: max 端点排除 {mm['detail']['max_excluded_record_ids']}，"
              f"各留一均值 {[x['mean_text'] for x in mm['detail']['all_leave_outs']]}")
    check(bt.result.max_accepted == 0, "两单均不得用甲")
    check(not bt.empty_issue.issued, "空案不得作为领定案发出")

    # ------------------------------------------------------------------ 4
    hr("4. 恢复原测，但若车间先锁甲给外来工位：当前案也不得发")
    lk = S.scenario_external_lock()
    pre = lk.result_before.best.assignments[0]
    print(f"  无锁时原案: 序号{pre.seq} {pre.order_id} <- 尺甲（{lk.result_before.best.plan_id}）")
    print(f"  调度台已知锁: {lk.lock.lock_id} 尺甲 -> {lk.lock.post} / 持尺人 {lk.lock.holder} "
          f"段落 {lk.lock.segment}（{lk.lock.locked_at}）")
    print(f"  对旧案重新签发 -> issued={lk.stale_issue.issued}；原因: {lk.stale_issue.reason}")
    check(not lk.stale_issue.issued, "锁先于签发时，原当前案被拒发")
    print(f"  重新规划: 受理 {lk.result_after.max_accepted} 单")
    print(f"  暂缓依据: {lk.result_after.deferred[0].summary}")
    lc = next(c for c in lk.result_after.deferred[0].checks if c["stage"] == "locked")
    check(lc["detail"]["lock_id"] == "LK-EXT-01" and lc["detail"]["segment"] == "SEG-AM",
          "暂缓可查到是哪一段/哪个岗位锁住了尺")

    # ------------------------------------------------------------------ 5
    hr("5. 另两把尺分别适合不同范围；错放一把就只成一单")
    ri = S.scenario_two_rulers_range_instance()
    for name, ci_x, win in [("尺乙[2,3,4]", ri.yi_issuance, S.W24),
                            ("尺丙[8,9,10]", ri.bing_issuance, S.W8_10)]:
        an = ci_x.chart.analysis
        print(f"  {name}: 留一区间 {an.interval_text()}；对窗 {win.text()} -> "
              f"{'容纳' if an.evaluate(win).fits else '不容'}")
    print("  正确匹配案（最大化 2 工序，按开工排序写序号）:")
    for a in ri.result.best.assignments:
        print(f"    序号{a.seq} {a.order_id}（{a.start_at[11:16]}，窗 {a.window_text}）<- {a.ruler_id}")
    check(ri.result.max_accepted == 2 and ri.issue.issued, "两把尺各合其窗，受理两单并实发")
    check(ri.wrong_edge_high_to_yi.stage == "range_mismatch"
          and ri.wrong_edge_low_to_bing.stage == "range_mismatch", "错配边在范围检查即被拒")
    print(f"  错放：{ri.misplaced_lock.lock_id} 尺乙被锁在 {ri.misplaced_lock.post}（{ri.misplaced_lock.holder}）")
    print(f"  错放后重排: 受理 {ri.misplaced_result.max_accepted} 单 -> "
          f"{[(a.order_id, a.ruler_id) for a in ri.misplaced_result.best.assignments]}")
    low = next(d for d in ri.misplaced_result.deferred if d.order_id == "WO-LOW")
    for c in low.checks:
        print(f"    低段工单对 {c['ruler_id']} 的检查: {c['stage']}")
    check(ri.misplaced_result.max_accepted == 1, "错放一把（尺乙离位）就只成高段一单")
    check(not ri.manual_wrong_issue.issued and "range_mismatch" in ri.manual_wrong_issue.reason,
          "手工强派 WO-HIGH->尺乙 被拒并附端点证据")

    # ------------------------------------------------------------------ 6
    hr("6. 六次重复校验只有一个实测特别大")
    six = S.scenario_six_repeats()
    print_loo(six.analysis)
    six_v = six.analysis.evaluate(S.W46)
    print(f"  该尺留一区间 {six.analysis.interval_text()} 对下一道工序闭窗 [4,6] -> "
          f"{'可替该工序' if six_v.fits else '不可'}（{six_v.status}）")
    check(six.analysis.n == 6 and six.analysis.min_mean == 4
          and six.analysis.max_mean == Fraction(24, 5),
          "六拍留一：最小 4（删大值），最大 24/5=4.8（删任一 4）")
    check(six_v.fits, "六次重复中仅一个大值，留一极端仍在 [4,6] 内，尺可进下一道工序")

    # ------------------------------------------------------------------ 7
    hr("7. 重复导入不增样本；不足三次可核读数不出证")
    dup = S.scenario_duplicate_import()
    print(f"  导入含同原测的重复行后: 去重样本={dup.unique_count}（重复行 {dup.duplicate_rows} 条），"
          f"整批再导一次仍为 {dup.reimport_twice_count}；留一 {dup.analysis.interval_text()}")
    check(dup.unique_count == 3 and dup.reimport_twice_count == 3, "同一原测重复导入不增加样本数")
    gate = S.scenario_under_three()
    print(f"  仅两条实录出图被拒: {gate.too_few_error}")
    print(f"  第三条签名伪造/不可核被剔除后: {gate.tampered_error}")
    check(bool(gate.too_few_error) and bool(gate.tampered_error), "一轮至少三次各可核读数的闸门生效")

    # ------------------------------------------------------------------ 8
    hr("8. 验收事件① 五个重复改窗（路线A：图在车间，离线随窗反复对比+重排）")
    f5 = S.scenario_five_changes_route_a()
    print(f"  {'版':>2} {'闭窗':<9} {'判定':<12} {'受理':>4} {'领定':<14} 改窗通知身份/材料")
    for st in f5.steps:
        target = f"{st.best_order}<-{st.best_ruler}" if st.best_order else "（暂缓）"
        print(f"  V{st.version} {st.window_text:<9} {st.verdict_status:<12} {st.accepted:>4} "
              f"{target:<14} {st.acceptance['issuer_id']}/{st.material_id} tag✓")
        acc = accept_envelope(f5.world.registry,
                              next(n.envelope for n in f5.book.notices if n.version == st.version))
        check(acc.ok, f"第{st.version}次改窗通知实发且身份确证")
    check([st.verdict_fits for st in f5.steps] == [True, False, False, True, True],
          "五次改窗的离线判定序列为 纳/拒/拒/纳/纳")
    check([st.accepted for st in f5.steps] == [1, 0, 0, 1, 1],
          "调度案随窗重排：受理数 1/0/0/1/1")
    check(f5.final_issue.issued, "恢复原窗后的领定案重新实发")

    # ------------------------------------------------------------------ 9
    hr("9. 路线B 对照：客户拿不同范围问多把尺，只收具名证词；改窗须重新问")
    b5 = S.scenario_five_inquiries_route_b()
    for idx, iss in enumerate(b5.issuances, 1):
        t = iss.testimony
        print(f"  第{idx}问 {t.ruler_id} @ 窗 {t.window.text()} -> {t.verdict}（{t.verdict_zh()}）"
              f"  证词 {t.testimony_id} 密封 {iss.envelope.material_id}")
    check(b5.verdicts == ["within_verified_range", "outside_range", "outside_range",
                          "within_verified_range", "within_verified_range"],
          "五次改窗对应五次新询问，证词判定与路线A离线结论一致")
    sample = b5.issuances[0].envelope.payload
    check("readings" not in sample and "loo" not in sample, "路线B证词不含任何复测明细/均值/端点")
    print(f"  预约簿: {len(b5.appointments.appointments)} 个预约全部 done 且挂接 inquiry")
    print(f"  旧证词按当时材料重验: {b5.old_reverify.issuer_id}/{b5.old_reverify.material_id} ✓")
    print("  一次询问多把尺/不同范围:")
    for iss in b5.multi_issuances:
        print(f"    {iss.testimony.ruler_id} @ {iss.testimony.window.text()} -> "
              f"{iss.testimony.verdict_zh()}（{iss.testimony.verdict}）")
    check(all(i.confirmed.issuer_id == "CAL-OFFICE-01" for i in b5.multi_issuances),
          "多尺询问的具名证词均经检定处身份确证；旧单由当时签见查证")

    # ------------------------------------------------------------------ 10
    hr("10. 验收事件② 追认那份大读数属另一支尺：新身份重办，旧证当时材料重验")
    rat = S.scenario_ratification()
    print(f"  追认书 {rat.deed_envelope.artifact_id}: 签发确证={rat.deed_confirmed.issuer_id} "
          f"材料={rat.deed_confirmed.material_id}")
    p = rat.deed_envelope.payload
    print(f"    {p['target_record_id']}（值 {p['value_text']}）: {p['registered_ruler']} -> {p['ratified_ruler']}")
    check(rat.deed_confirmed.issuer_id == "RATIFY-BOARD-01", "追认以独立委员会身份实发并确证")
    print(f"  旧甲图 {rat.old_jia_chart.chart.chart_id} 用当时材料重验: "
          f"{rat.old_chart_reverify.issuer_id}/{rat.old_chart_reverify.material_id} ✓")
    print(f"  旧调度单 {rat.old_order_issue.envelope.artifact_id} 重验: "
          f"{rat.old_order_reverify.issuer_id} ✓")
    print(f"  甲新身份重办（新复测 [4,5,6]）: {rat.jia_redo_chart.chart.identity_id}")
    print(f"    新留一区间 {rat.jia_redo_chart.chart.analysis.interval_text()}，"
          f"封材 {rat.jia_redo_chart.confirmed.material_id}，supersedes={rat.jia_redo_chart.chart.supersedes}")
    print(f"  乙新身份对照吸收被追认的 JIA-R3=8: n={rat.yi_new_analysis.n}，"
          f"min={fmt_fraction(rat.yi_new_analysis.min_mean)}（排除 {rat.yi_new_analysis.min_endpoint.record_ids}），"
          f"max={fmt_fraction(rat.yi_new_analysis.max_mean)}（排除 {rat.yi_new_analysis.max_endpoint.record_ids}）")
    check(rat.yi_new_analysis.max_endpoint.record_ids == ("JIA-R3",),
          "追认记录在乙的新留一中成为最大端点所排除的实录，归属链可核")
    check(rat.jia_redo_chart.chart.identity_id != rat.old_jia_chart.chart.identity_id,
          "被追认修改的对照以新身份重办，旧出证不被改写")

    # ------------------------------------------------------------------ 11
    hr("11. 验收事件③ 一轮已结记录重开：凭实发确证的重开令，另用密封材料")
    ro = S.scenario_reopen()
    print(f"  结册封签 {ro.closure_record.envelope.artifact_id} 材料={ro.closure_record.envelope.material_id}；"
          f"结册后追加读数被拒: {ro.closed_add_error[:48]}…")
    print(f"  结册后直接出新图被拒: {ro.closed_chart_error[:48]}…")
    print(f"  伪造/篡改重开令被拒: {ro.forged_error[:60]}")
    check(bool(ro.closed_add_error) and bool(ro.closed_chart_error) and bool(ro.forged_error),
          "已结轮次不可擅改；伪造重开令拒收")
    print(f"  有效重开令 {ro.reopen_env.artifact_id}: 确证={ro.reopen_confirmed.issuer_id} "
          f"材料={ro.reopen_confirmed.material_id}（与结册封材 {S.MAT_CLOSE} 不同）")
    print(f"  重开后补入 DING-R4=6 并重办图 {ro.new_chart.chart.chart_id} "
          f"n={ro.new_chart.chart.analysis.n} 校核={'通过' if ro.new_chart.consistency_ok else '失败'}")
    print(f"  旧结册用当时材料重验: {ro.closure_reverify.issuer_id}/{ro.closure_reverify.material_id} ✓；"
          f"重开令归档重验: {ro.reopen_reverify.material_id} ✓")
    check(ro.reopen_confirmed.issuer_id == "CAL-ARCHIVE-01"
          and ro.reopen_confirmed.material_id == S.MAT_REOPEN, "重开以档案保管身份+独立封材确证生效")
    check(ro.new_chart.consistency_ok, "重开后新图仍可校核")

    # ------------------------------------------------------------------ 12
    hr("12. 久置后自动失效日期（调度台独自掌握）")
    ex = S.scenario_expiry()
    print(f"  尺戊 valid_until=2026-11-30；以 2026-12-01 规划 -> 边状态 {ex.expired_edge.stage}")
    print(f"  临界日 2026-11-30 当天 -> {ex.boundary_edge.stage}（失效日当日仍有效）")
    print(f"  尺己 valid_until=2027-12-31 -> {ex.fresh_edge.stage}；规划案领到: "
          f"{ex.result.best.assignments[0].ruler_id}（序号{ex.result.best.assignments[0].seq}）")
    check(ex.expired_edge.stage == "expired" and ex.boundary_edge.stage == "ok"
          and ex.result.best.assignments[0].ruler_id == "尺己", "久置失效自动剔除，临界日闭界处理")

    # ------------------------------------------------------------------ 13
    hr("13. 验收总账")
    print("  三组必验事件均以‘实发信封 + 身份确证’通过，且各自使用不同密封材料：")
    print("    五个重复改窗 : DISPATCH-DESK / SEAL-DISP-LEAD-01 + SEAL-DISP-TAPE-02（5 封）")
    print("    追认大读数   : RATIFY-BOARD-01 / SEAL-RATIFY-BOARD-01（追认书 1 封）")
    print("    已结轮重开   : CAL-ARCHIVE-01 / SEAL-REOPEN-ARCHIVE-01（重开令）"
          " + CAL-OFFICE-01 / SEAL-CLOSE-SEAL-01（旧结册）")
    print("  原有单次校准照用：本演练不改动 probestation 旧探头台的单次/分段校准与 37 项旧自检。")
    passed = sum(1 for ok, _ in CHECKS if ok)
    print(f"\n  演示内联核对 {passed}/{len(CHECKS)} 通过。")
    print("  完整断言：python3 -m tests.run_ruler_tests（44 项）；"
          "全套：python3 -m tests.run_tests（81 项）。")
    print("\n完成。")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())

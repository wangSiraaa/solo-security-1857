# 探头认证站 与 独立采样台（本地演练模拟）

六支采样探头被检修员插回任意槽位后，校准室如何在 **没有身份↔槽号总表**、
**拍数少于探头数**、且允许出现 **缺读格** 的条件下，认清每支实际在哪个槽，
并出具一份可以复核归属的读数单。

全部是虚构设备与消息校验（标准库 HMAC-SHA256），不接触真实硬件。
无第三方依赖，仅需 Python 3。

> **第二部分 `rulerstation/`（尺具留一校验与调度台）** 是同一虚构世界里的
> 新任务：六次重复中一个实测特别大时，用**留一极端图**判断一把尺能替谁进
> 下一道工序，并由调度台按闭窗/久置失效/岗位锁做最大受理匹配。见下文
> [第二部分：尺具留一校验与调度台](#第二部分尺具留一校验与调度台rulerstation)。

## 快速开始

```bash
python3 demo.py                 # 旧探头台逐条演示下面每个场景
python3 ruler_demo.py           # 尺具留一 + 调度 + 三起验收事件的端到端 walkthrough
python3 -m tests.run_tests      # 全套 81 项自检（旧探头台 37 + 尺具站 44，无 pytest 也可运行）
python3 -m tests.run_ruler_tests  # 只跑尺具站 44 项
```

## 总体结构

```
probestation/
  crypto.py     HMAC-SHA256、规范化编码、新鲜随机数
  entities.py   探头出厂身份材料 + 每场次的签验回单（不含槽名）
  rig.py        物理插槽、内部接线、独立采样台与签名记录、交接日志校验
  reconstruct.py 由“已校验拍”做约束重建（含可复核证据、歧义保留）
  plan.py       两路询问：预编并行计划 preplan / 在场点名器 rollcall
  calibrate.py  每支自己的分段标定曲线 + 读数单（未定名槽只留原始读数）
  scenarios.py  各演练场景的装配与“答案单”
tests/          自检
demo.py         端到端演示
```

## 安全/物理模型（要点）

- **每拍**点名一组具名探头同时点亮各自触点。采样台另一侧 **只按物理槽记录
  响应位**，因而只知道 `落在此槽的探头 ∈ 本拍点名组`，不知道是谁。
- **缺读格**是显式的 `None`，由采样台连同本拍其它位一起签名。
- 内部接线 `ContactBus` **只** 供 `Rig.stimulate` 让触点真正响应；认证/重建
  程序只拿到 **已校验的签名记录**，从不读取接线。测试在记录完成后故意破坏
  接线，结果不变（`test_certify_never_touches_wiring`）。
- 采样记录带 **会话随机数** 签名；上一班的记录/回单因 nonce 不符被拒收
  （`test_stale_record_rejected`）。
- 每支探头的 **回单** 用其出厂密钥对 `(probe_id, 本次nonce, 挑战号)` 签名，
  只证明“该身份本场回答过”，**不带槽名**。

## 两层推理（关键设计）

1. **物理归属（响应位）**：针对 **实际点名组**（本场签名，绝不会错）：
   - 位=1 → 该槽的探头在点名组内；
   - 位=0 → 该槽的探头不在点名组内；
   - 缺读 → 跳过。
   因此 **缺读只会减少信息，永远不会制造矛盾**（`test_empty_domain_never_from_missing`）。

2. **定名（回单认证）**：要把某槽 **写出名字**，还要求该候选探头的身份在本场
   有至少一份 **有效回单**。旧回单只证明别场回答过，于是该槽保留物理归属却
   **失去定名依据**——读数单保持原始读数、不硬写名字
   （`test_stale_receipt_removes_naming_grounds`）。

身份从不依据槽序、床号或读数相像来推断，只依据“响应位 + 单槽单支 + 回单认证”。

## 并行 5 拍码（预算内全认回）

```
P-A1 00001   P-B2 00010   P-C3 01100
P-D4 10101   P-E5 11010   P-F6 11111
```

每列表示该探头在第 b 拍是否被点名。每列权重 3、两两码距 ≥ 2、5 拍 **少于**
6 支探头（逐个叫号必超预算）。第 b 拍点名组：

```
0:{D4,E5,F6}  1:{C3,E5,F6}  2:{C3,D4,F6}  3:{B2,E5,F6}  4:{A1,D4,F6}
```

**保证**：任一物理槽整轮 **至多缺读 1 格** 时，所有插入方式仍被唯一确定。
`verify_injectivity` 对 720 种插入 × 46656 种“每槽缺 0/1 格”模式做了穷举证明
（结果 `True`；该穷举约 90 秒，故默认测试不跑它，用较短证明+抽样覆盖）。

**超出承诺范围**（例如同一对槽连续丢两拍共同格）时不硬猜，保留 **可查歧义**：
相关槽不命名、在读数单中保留原始读数，并给出“可对调”的见证
（`sheet_with_checkable_ambiguity` 与 `swap_witnesses`）。

## 两路询问（任选其一）

- **预编并行计划 `PreplanStrategy`**：进场前把整套拍固定好（`preset_beats()`），
  现场只从带会话凭据的记录重建。封闭工位内不能临时追加。
- **在场点名器 `RollcallStrategy`**：每完成一拍（真实响应位 + 可信回单）后，
  只对 **仍分不清的槽** 追加一问，把余下次数用在发生缺读处；需点名器在线并
  保管前后问答关系。首拍全暗仍能在 5 拍内补问认回；全部 720 种插入均在 5 拍
  内完成（`test_rollcall_survives_full_dark_beat`、`test_rollcall_all_insertions_within_budget`）。

## 两个指定场景

- **场景A**（`scenario_a_unique_from_bijection`）：槽甲单独看仍符合 `P-B2` 与
  `P-E5` 两支；结合其它槽的可靠应答与“一支只能插一槽”，甲被唯一确定为
  `P-B2`。证据类型记为 `bijection`，并列出被排除候选及原因。
- **场景B**（`scenario_b_genuine_swap`）：`P-A1`（码 00001）与 `P-B2`（码 00010）
  仅靠第 3、4 拍区分；当甲、乙两槽恰好同时丢了这两拍，A1/B2 可在甲乙间
  真实对调——这是不可再分的真歧义。其余四槽仍能定名且与真实一致；读数单
  对甲、乙 **不写名字、不换算**，只留原始读数，并附“可对调”的两种完成见证。

## 退化与恢复检查

- 移去一格本次响应：保留该槽 **依据**（`drop_one_cell` → `grounds()`）。
- 改成上一班的旧回单：该探头失去定名依据，但物理归属仍在
  （`stale_receipt_run`；旧记录整体则整拍拒收）。
- 恢复认证材料，**仅替换校准室自己的分段曲线**：已认清的归属不变，实际签出的
  换算值改变（`curve_only_change`，`test_curve_change_keeps_attribution_changes_values`）。

## 读数单规则

`calibrate.issue_report`：仅对 **已定名** 的槽，用该身份自己的分段曲线换算
当天的小整数；**未定名的槽只保留原始读数、绝不挑一个名字**。
每行附证据（支撑拍与排除理由）以便复核归属。

## 已知边界

- 承诺仅在“每槽整轮至多缺 1 格”内成立；越界时输出可查歧义而非猜测，且
  **任何已写出的名字在穷举 720 种插入下都正确**（`test_beyond_guarantee_never_wrong_on_exhaustive_scan`）。
- 这是演练模拟：密钥、随机数与设备均为虚构，不作真实安全用途。

---

# 第二部分：尺具留一校验与调度台（`rulerstation/`）

旧探头台靠安装点名还原具名测量、再做分段换算（即上面的 `probestation`，
**原样保留、37 项旧自检全部仍通过**）。新任务在同一虚构计量世界里换了对象：
**尺具（尺甲/尺乙/尺丙……）的重复复测与工序调度**。本部分是一个独立的
纯标准库包，复用 `probestation.crypto` 的 HMAC 规范化编码作为密封原语。

## 任务要点与本实现的完成方式

题目给了两条路线、要求任选一种完成；**本实现以路线 A 为主完成，并把路线 B
也完整实现**（共享同一个可校核留一引擎与密封/身份台账），因此两种验收视角
都可运行、可测试：

- **路线 A（主）**：检定处直接出具**有序复测 + 可校核留一极端图**
  （`office.CalibrationOffice.issue_chart` → `loo.LooChart` + 密封信封）。
  车间拿到全部实录与端点归属，可**离线**对任意工序闭窗反复对比、随五次改窗
  重排调度案；图由检定方按项目控准（`register_project` + `project_control`，
  未登记项目不出证），封签后任何人改 payload 都会被标签与重算双重发现。
- **路线 B（并实现）**：客户持不同接纳范围向检定处询问多把尺
  （`inquiry.Inquiry` / `office.answer_inquiry` + `inquiry.AppointmentBook`），
  只收到每把尺一份**具名证词**：`within_verified_range`（已核范围内）或
  `outside_range`（区外），payload 中**没有读数、均值、端点**；窗口被封进
  证词，临时改窗必须重新询问；调度台管预约；旧单凭当时签见（台账里的材料
  快照）重验。

## 唯一的数值判据（与题面逐数对齐）

对一轮 `n` 条**去重后、各可核**的实录，删去恰好一条、对其余 `n-1` 条取算术
平均（`Fraction` 精确运算，闭区间边界等号接纳）。一把尺对某工序窗
`[lo, hi]` 可用，当且仅当**留一极端区间整体落入闭窗**：

```
lo <= min_{i} mean(rest except i)  且  max_{i} mean(rest except i) <= hi
```

| 题面锚点 | 数据 | 留一结果（含端点排除的实录） | 对窗 [4,6] 的结论 |
|---|---|---|---|
| 尺甲三次实测 | `[4,4,8]`（记录 JIA-R1/R2/R3，源测 ORIG-001/002/003） | 均值 `4`（删 JIA-R3=8，最小端点）；均值 `6`（删 JIA-R1 或 JIA-R2 任一 4，最大端点有两份见证） | `[4,6]⊆[4,6]` 闭界容纳 → 尺甲分给**较早甲工单** `WO-JIA-EARLY`（08:00） |
| 只把大读数更成十 | `[4,4,10]` | 最小 `4`（删大记录 JIA-R3=10）；**最高 `7`**（删任一 4 后大值仍在） | `[4,7]` 不被 `[4,6]` 包含（max 7>6）→ **两单均不得用甲** |
| 恢复原测 + 车间先锁甲给外来工位 | `[4,4,8]` + `Lock(LK-EXT-01, 尺甲, 外来工位-X3, SEG-AM)` | 图仍为 `[4,6]`，但尺被调度台已知锁占用 | 锁前案 `PLAN-BEST` 对锁后状态**签发被拒**；重新规划受理 0 单，暂缓诊断点名锁段/岗位 |
| 另两把尺各合不同范围 | 尺乙 `[2,3,4]` → 区间 `[2.5,3.5]` 合窗 `[2,4]`；尺丙 `[8,9,10]` → `[8.5,9.5]` 合窗 `[8,10]` | 正确匹配：序号1 低段早单→尺乙，序号2 高段晚单→尺丙，**受理 2 单** | 尺乙错放/锁到高段岗位后，低段单无尺（尺乙 locked、尺丙 range_mismatch），**只成高段 1 单**；手工强派 `WO-HIGH→尺乙` 被拒并附端点证据 |
| 六次重复仅一个大值 | `[4,4,4,4,4,8]` | 最小 `4`（删 SIX-R6=8）；最大 `24/5=4.8`（删任一 4，5 份端点见证） | `[4,4.8]⊆[4,6]`，这把尺仍可替 `[4,6]` 的下一道工序 |

其它硬规则均有测试钉住：

- **一轮至少 3 次各可核读数**：`readings.certified_readings` /
  `office.issue_chart` 对不足 3 条唯一可核读数抛 `RoundGateError`；伪造标签
  的实录按不可核剔除（`test_round_gate_refuses_two_readings_and_tampered_record`）。
- **重复导入同一原测不增样本**：按 `source_id` 去重，新导入行即使换了
  `record_id` 也折叠；两个等值但源测不同的 `4` 仍是两份实录
  （`test_duplicate_import_same_original_does_not_grow_sample`）。
- **追认修改 → 新身份重办；旧出证当时材料重验**：
  `scenarios.scenario_ratification` 中追认书 `DEED-RATIFY-JIA-R3` 由
  `RATIFY-BOARD-01` 用 `SEAL-RATIFY-BOARD-01` 实发确证，把 JIA-R3=8 改归
  尺乙；甲以新轮次 `ROUND-JIA-R2` + 新身份 `CAL-ID::尺甲::ROUND-JIA-R2::v2-NEW`
  （新复测 `[4,5,6]`，图 `CHART-JIA-REDO-V2`，`supersedes=CHART-JIA-001`）
  重办；乙的新对照吸收该记录（n=4，最大均值 `28/3` 的端点恰恰排除 JIA-R3）；
  旧甲图与旧调度单分别用台账快照材料 `SEAL-CAL-WAX-01` / 调度铅封重验通过。
- **原有单次校准照用**：未改动 `probestation/` 任何文件的行为，旧 `demo.py`
  与 37 项旧测试照常通过。

## 调度台语义（`rulerstation/dispatch.py`）

调度员独自掌握三类图/办公室都看不到的状态：

1. 工序闭窗（`WorkOrder.window`；五次改窗是 `windows.WindowChangeBook` 里
   五封 `window_notice`，版本 V1…V5，交替用调度铅封/改窗密封签）；
2. 久置自动失效日期（`RulerProfile.valid_until`，规划日 `as_of` 晚于该日即
   `expired`；失效日当天仍有效，闭界处理）；
3. 已在不同岗位锁给他人的尺（`Lock`：锁号/岗位/持尺人/段落/时间）。

求解与输出：

- 边可行性 `Dispatcher.check_edge` 依次给出可追溯状态 `ok / expired / locked /
  range_mismatch / no_chart`；`range_mismatch` 的明细带全部留一均值与两端点
  排除的实录，`locked` 带锁号、段落、岗位、持尺人——满足“暂缓要查原观测或
  哪一段锁住了尺”。
- `Dispatcher.plan` 用 DFS 枚举**所有最大基数可行匹配**：一个待办至多一把尺；
  同一 `(尺, 工序段)` 至多一次（同段不两派；不同段可复用，有专门测试）。
  目标字典序：**先最大化受理工序数 K，再在 K 个最大案中按被派工单的开工排名
  字典序优先最早开工**，最后按指派签名做确定性兜底。
- 每个 `Plan` 的 `Assignment` 都带 `seq`（按开工排序从 1 编号）；
  `DispatchResult.all_max_plans` 返回全部写明序号的可行案（题面允许同序返回
  任一）。另有经典 Kuhn 增广路 `maximum_matching_cardinality` 与枚举器互验。
- `issue_plan_with_profiles` 签发前对每条边**按当前看板状态复核**（锁可能在
  算案后才加），并做 `(ruler, segment)` 重复领用检查；空案拒绝签发。成功则
  产出 `dispatch_plan` 密封信封并入台账，`IssueOutcome.confirmed` 即身份确证。

## 三起验收事件与密封材料（`rulerstation/scenarios.py`）

题面要求“五个重复改窗、一次追认大读数属另一支尺、一轮已结记录重开”都以
**实发和确证身份**验收，且允许各自用不同密封材料。每个场景都建独立的
`SealRegistry + IssuanceLedger + ReadingSeal + CalibrationOffice + Dispatcher`
世界，所有产物是真正 HMAC 签名的 `SealedEnvelope`（不是内存里的裸数）：

| 验收事件 | 场景函数 | 实发产物 | 确证身份 / 密封材料 |
|---|---|---|---|
| 五个重复改窗 | `scenario_five_changes_route_a`（B 路对照 `scenario_five_inquiries_route_b`） | 5 封 `window_notice`（+ 随窗重排的领定案；B 路另发 5 封 `named_testimony` + 5 个预约） | `DISPATCH-DESK` / `SEAL-DISP-LEAD-01`、`SEAL-DISP-TAPE-02` 交替；B 路旧证词用 `SEAL-TESTIMONY-OLD-01` 快照重验 |
| 追认大读数属尺乙 | `scenario_ratification` | `ratification_deed` + 甲/乙两张新身份图 + 旧图/旧单台账重验 | `RATIFY-BOARD-01` / `SEAL-RATIFY-BOARD-01`；重办图用 `SEAL-CAL-TAPE-02`；旧证 `SEAL-CAL-WAX-01` |
| 已结轮记录重开 | `scenario_reopen` | 结册 `round_closure`、被篡改重开令拒收、有效 `reopen_order`、重开后新图 | 重开令 `CAL-ARCHIVE-01` / `SEAL-REOPEN-ARCHIVE-01`；旧结册 `CAL-OFFICE-01` / `SEAL-CLOSE-SEAL-01` 仍可当时材料重验 |

`rulerstation/acceptance.py` 的 `accept_envelope` 是统一验收入口：标签验不过、
签发人与材料持有人不一致、`expected_issuer` 不符都返回 `ok=False`。

## 模块结构

```
rulerstation/
  seals.py       密封材料/信封/登记处/签发台账（HMAC-SHA256，可快照当时材料重验）
  readings.py    实录 Reading、原测 source_id 去重、ReadingSeal 逐条可核、Round、>=3 闸门
  loo.py         精确 Fraction 留一极端计算、LooChart、闭窗包含判定、payload 独立重算校核
  windows.py     闭窗 Window、版本化密封改窗簿 WindowChangeBook
  inquiry.py     路线B：Inquiry/InquiryItem、具名 Testimony（仅范围内/区外）、AppointmentBook
  dispatch.py    调度台：WorkOrder/Lock/RulerProfile、边诊断、最大匹配枚举+最早开工优先、编号案、签发复核
  office.py      检定处：项目控准、轮次开/结/重开、路线A 出图、路线B 应答、旧证重验
  acceptance.py  实发+确证身份的统一验收入口
  scenarios.py   全部指定场景的装配与“答案单”
ruler_demo.py    端到端中文 walkthrough（40 项内联核对）
tests/test_ruler_suite.py  尺具站 44 项自检（纯函数断言，pytest 亦可收集）
tests/run_ruler_tests.py   尺具站专用 runner
```

## 运行

```bash
python3 ruler_demo.py             # 观看全部场景与数值
python3 -m tests.run_ruler_tests  # 44/44
python3 -m tests.run_tests        # 旧 37 + 新 44 = 81/81
```

可直接调用的最小核心：

```python
from fractions import Fraction
from rulerstation import Reading, compute_loo, Window

readings = [Reading.make("R1", 4, source_id="O1", seq=1),
            Reading.make("R2", 4, source_id="O2", seq=2),
            Reading.make("R3", 8, source_id="O3", seq=3)]
a = compute_loo(readings, ruler_id="尺甲")
assert (a.min_mean, a.max_mean) == (Fraction(4), Fraction(6))
assert a.min_endpoint.record_ids == ("R3",)
assert a.evaluate(Window.parse("w", 4, 6)).fits
```

## 已知边界（第二部分）

- 与旧站一致，密钥/随机数/尺具/岗位均为虚构模拟，HMAC 仅作消息校验占位，
  不作真实计量或安全用途。
- 调度枚举面向演练规模（题面为 2–4 笔待办/尺具）；生产规模应换用带权二分
  匹配/约束求解，但目标字典序（最大基数 → 最早开工）与边诊断语义不变，
  `maximum_matching_cardinality` 已给出经典增广路基数实现可直接替换枚举器。
- “同段”按 `(尺, 工序段)` 作用域解释：同一尺在不同段可分别派工，同段内
  一单尺子只能领一次；该解释有 `test_segment_exclusivity_same_segment_blocks_reuse_other_segment_allows`
  钉住，若实际工序语义把“段”定义为全天时段，把所有工单的 `segment` 设为
  同一值即退化为全局唯一匹配。

#!/usr/bin/env python3
"""分餐放行核验：题目场景端到端演示与规则断言。

直接跑领域服务（不经 HTTP），把 6 桌 / 7 桌的完整流程走完，
最后打印接待核对结果。可用独立临时库运行：

    WORKBENCH_DB=runtime/demo.sqlite3 python3 -m scripts.demo_meal_release
"""
from __future__ import annotations

import os
import tempfile

from app.services.meal_release import (
    SHARED_RELEASE_WAIT_SECONDS,
    MealReleaseError,
    meal_release_service as svc,
)

PASS = "✅"
FAIL = "❌"
_checks: list[tuple[bool, str]] = []


def check(condition: bool, label: str) -> None:
    _checks.append((bool(condition), label))
    print(f"  {PASS if condition else FAIL} {label}")
    if not condition:
        raise AssertionError(label)


def expect_error(label: str, fn, *args, **kwargs) -> str:
    try:
        fn(*args, **kwargs)
    except MealReleaseError as exc:
        check(True, f"{label} → 被拒绝：{exc}")
        return str(exc)
    raise AssertionError(f"{label} 应当被拒绝但成功了")


def main() -> None:
    # 独立空库，避免污染默认 runtime/workbench.sqlite3。
    tmp_dir = tempfile.mkdtemp(prefix="meal-release-")
    os.environ["WORKBENCH_DB"] = os.path.join(tmp_dir, "demo.sqlite3")
    # 延迟到设置环境变量后再导入 store，让演示落库到独立临时库。
    from app.store import Store  # noqa: WPS433
    import app.services.meal_release as mr_module
    mr_module.store = Store()

    print("== 开局：6 桌六席，1、2 号位两份已实际送达；7 桌请求密封餐 ==")
    svc.reset(now=10_000)
    snap = svc.snapshot()
    check(len(snap["tables"][0]["seats"]) == 6, "6 桌共六席")
    initial_deliveries = snap["deliveries"].copy()
    check([(d["seat_no"], d["ref_id"]) for d in initial_deliveries] == [(1, "B-01"), (2, "B-02")],
          "已送达的两份归 1、2 号位（送达台账）")

    print("\n== 1. 4 号位补报花生严重过敏：原拼盘停发、旧临时单作废、已送达记录保留 ==")
    report = svc.report_allergy("6", 4, "花生")
    check(report["stopped_shared_dishes"] == ["P-01"], "原花生拼盘立即停发")
    check("V6-4-TMP" in report["invalidated_vouchers"], "4 号位旧临时单被作废")
    check(report["preserved_deliveries"] == [], "4 号位本无送达，无需回改；其他席送达不受影响")
    snap = svc.snapshot()
    check(
        all(d["id"] in {x["id"] for x in initial_deliveries} for d in snap["deliveries"]),
        "晚报后送达台账一条未改、未删（晚报不能把送达记录改成未上）",
    )
    check(len(snap["deliveries"]) == 2, "已送达两份仍然保留")
    voided_scan = svc.scan_voucher("V6-4-TMP")
    check(voided_scan["accepted"] is False, "扫描已作废临时单：不予放行并登记原因")
    safe_voucher = report["issued_voucher"]
    check(svc.scan_voucher(safe_voucher)["accepted"] is True, "换发的新密封餐凭证可通过扫描")

    print("\n== 2. 厨房确认三份不接触花生的独立密封餐 ==")
    prepared = svc.kitchen_prepare_sealed("B-SAFE", allergens=[], qty=3)
    check(len(prepared["created"]) == 3, "三份密封餐入库")

    print("\n== 3. 接待扫描 6 桌和 7 桌领取凭证（补报后双桌扫描） ==")
    # 6 桌：3、5、6 持原临时单，4 持换发凭证；7 桌持自己的临时单。
    scan_targets = ["V6-3-TMP", safe_voucher, "V6-5-TMP", "V6-6-TMP", "V7-1-TMP"]
    scan_results = {code: svc.scan_voucher(code) for code in scan_targets}
    check(all(r["accepted"] for r in scan_results.values()), "5 张有效凭证扫描全部通过")
    check(scan_results["V7-1-TMP"]["table_no"] == "7", "7 桌凭证独立成桌，不会错领到 6 桌")

    print("\n== 4. 3、4、5、6 号均同意领取，逐席核验独立份餐（三份餐四席申请） ==")
    claims = []
    for seat, code in [(3, "V6-3-TMP"), (4, safe_voucher), (5, "V6-5-TMP"), (6, "V6-6-TMP")]:
        claims.append(svc.claim_sealed("6", seat, code))
    accepted = [(c["seat_no"], c["box_id"]) for c in claims if c["accepted"]]
    waiting = [c["seat_no"] for c in claims if not c["accepted"]]
    check(len(accepted) == 3, f"三份现成餐只发出三份：席位 {[s for s, _ in accepted]}")
    check(4 in [s for s, _ in accepted], "过敏席 4 号位优先拿到安全密封餐")
    check(len(waiting) == 1 and waiting[0] == 6, "6 号位凭证转等待，等厨房补第四份")
    allocated = {box["seat_no"]: box["box_id"] for box in svc.snapshot()["boxes"] if box["status"] == "已送达"}
    check(set(allocated) == {1, 2, 3, 4, 5}, "三盒现成餐实际给了 3、4、5 号位（连同开局 1、2 号）")
    expect_error("6 号位拿已转等待凭证再领", svc.claim_sealed, "6", 6, "V6-6-TMP")
    expect_error("用错席位的凭证领取", svc.claim_sealed, "6", 3, "V6-5-TMP")

    print("\n== 5. 7 桌密封餐请求仍待安排；前台确认 6 桌可等待合桌开饭 ==")
    merge = svc.mark_merge_wait("6", True)
    check(merge["merge_wait"] is True, "6 桌标记为可等待合桌开饭")
    check(svc.scan_voucher("V7-1-TMP")["accepted"] is True, "7 桌请求仍挂账，无在库餐可发")
    expect_error("7 桌凭证到 6 桌领取（桌号不符）", svc.claim_sealed, "6", 3, "V7-1-TMP")

    print("\n== 6. 共用菜：5 分钟计时内拒绝放行，原拼盘不得加发新一份 ==")
    confirm = svc.kitchen_confirm_shared("6", "P-01", "无花生安全拼盘", allergens=[])
    replacement = confirm["replacement_id"]
    check(confirm["wait_seconds"] == SHARED_RELEASE_WAIT_SECONDS, "安全共用菜放行等待 5 分钟")
    expect_error("计时未满 5 分钟放行共用菜", svc.release_shared, "6", replacement)
    expect_error("尝试放行原花生拼盘（维持停发）", svc.release_shared, "6", "P-01")

    print("\n== 7. 传菜员补传首道菜回执：一次只核销一个实际席位的同一份菜 ==")
    # 原菜与替代菜分别签发凭证，回执按 ref 分别核销、互不串用。
    original_voucher = svc.issue_voucher("6", 3, "independent", "B-SAFE-1", kind="首道菜回执凭证")
    first_receipt = svc.runner_receipt("6", 3, "B-SAFE-1", original_voucher["code"])
    check(first_receipt["receipt_no"] == "R-001", "首道菜回执只核销 3 号位这一个实际席位的同一份菜")
    expect_error("同一席位同一份菜重复回执",
                 svc.runner_receipt, "6", 3, "B-SAFE-1", original_voucher["code"])
    expect_error("一张回执想核销两个席位（席位不符）",
                 svc.runner_receipt, "6", 4, "B-SAFE-1", original_voucher["code"])
    replace_voucher = svc.issue_voucher("6", 3, "shared", replacement, kind="替代菜回执凭证")
    expect_error("替代菜与原菜混用凭证（ref 不一致）",
                 svc.runner_receipt, "6", 3, replacement, original_voucher["code"])
    second_receipt = svc.runner_receipt("6", 3, replacement, replace_voucher["code"])
    check(second_receipt["receipt_no"] == "R-002", "替代菜凭自己的凭证单独核销，与原菜各记一笔")

    print("\n== 8. 五分钟后再办 6 桌共用菜：整桌范围核验放行 ==")
    svc.advance_clock(SHARED_RELEASE_WAIT_SECONDS)
    release = svc.release_shared("6", replacement)
    check(release["scope"] == "整桌六席" and len(release["delivery_ids"]) == 6,
          "安全共用菜按整桌六席一次性放行、逐席留台账")
    check(svc.snapshot()["tables"][0]["dishes"][0]["status"] == "停发",
          "原拼盘始终停发，未给这桌增加新一份原菜")

    print("\n== 9. 接待对账：分餐单、实际领餐人、上菜范围、送达台账 ==")
    report_view = svc.reconcile()
    delivered = report_view["summary"]["delivered_independent"]
    check(report_view["summary"]["delivered_count"] == 5,
          "独立份餐共送达 5 份：开局 1、2 号 + 新领 3、4、5 号")
    check({(d["table_no"], d["seat_no"]) for d in delivered} == {("6", 1), ("6", 2), ("6", 3), ("6", 4), ("6", 5)},
          "三盒现成餐实际席位 = 3、4、5 号；开局两份仍是 1、2 号")
    check("7" in report_view["summary"]["pending_tables"], "7 桌密封餐还待安排")
    check("6" in report_view["summary"]["pending_tables"], "6 桌 6 号位仍等第四份密封餐")
    shared_ledger = [d for d in report_view["delivery_ledger"] if d["scope"] == "shared"]
    check(len(shared_ledger) == 6, "共用菜上菜范围覆盖整桌六席，每席一条记录")
    check(report_view["summary"]["receipt_count"] == 2, "传菜回执两条：原菜、替代菜分别核销")
    check(len(report_view["scan_log"]) == 8, "补报后双桌共扫描 8 次（作废单 1 张 + 6 桌有效 6 张 + 7 桌 1 张）")

    print("\n== 最终分餐单（厨房/传菜视角） ==")
    for table in report_view["tables"]:
        print(f"  {table['table_no']} 桌（合桌等待={table['merge_wait']}）")
        for seat in table["seats"]:
            names = "、".join(f"{d['name']}({d['ref_id']})" for d in seat["deliveries"]) or "—"
            print(f"    {seat['seat_no']}号位 忌口={seat['allergies'] or '无'} "
                  f"有效凭证={seat['active_vouchers'] or '无'} 已上=[{names}]")
        for dish in table["dishes"]:
            print(f"    共用菜 {dish['dish_id']} {dish['name']} -> {dish['status']}")
    print("  密封餐盒：")
    for box in report_view["boxes"]:
        print(f"    {box['box_id']} {box['status']} -> {box['table_no']}桌{box['seat_no']}号位")

    failed = [label for ok, label in _checks if not ok]
    print(f"\n{PASS if not failed else FAIL} 断言 {len(_checks)} 项，失败 {len(failed)} 项")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""分餐放行核验领域服务。

业务边界
========
厨房分餐单要让传菜员知道哪些席位马上能上、哪些还要等厨房确认。放行规则区分两类：

1. 独立份餐（密封餐盒）——按“席位”逐席核验：
   - 该席忌口与餐盒过敏原不冲突；
   - 宾客已同意领取；
   - 该席持有有效领取凭证（旧临时单被晚报作废后必须换新凭证）。
2. 整桌共用菜（拼盘）——按“整桌范围”核验：
   - 桌上任一仍可能夹到该菜的席位对该菜过敏原忌口，则整桌不放行；
   - 厨房已确认安全替代菜，且确认后等待时长满足（本场景 5 分钟）；
   - 原拼盘在过敏风险解除前停发，不得再给该桌增加新一份原菜。

不可变约束
==========
- 送达台账只追加、不修改：晚报忌口不能把已送达记录改成未上。
- 传菜回执一次只能核销“一个实际席位 × 同一份菜”，原菜与替代菜分别建凭证、分别核销。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.store import store

MODULE = "meal_release"

# 厨房确认安全共用菜后，整桌放行所需的等待时长（秒）。
SHARED_RELEASE_WAIT_SECONDS = 5 * 60


class MealReleaseError(ValueError):
    """领域规则被违反时抛出，消息可直接回给前台/传菜员。"""


def _seat(table: dict[str, Any], seat_no: int) -> dict[str, Any]:
    for seat in table["seats"]:
        if seat["seat_no"] == seat_no:
            return seat
    raise MealReleaseError(f"{table['table_no']}桌不存在{seat_no}号位")


def _find_table(state: dict[str, Any], table_no: str) -> dict[str, Any]:
    for table in state["tables"]:
        if table["table_no"] == table_no:
            return table
    raise MealReleaseError(f"{table_no}桌不存在")


def _voucher(state: dict[str, Any], code: str) -> dict[str, Any] | None:
    for voucher in state["vouchers"]:
        if voucher["code"] == code:
            return voucher
    return None


def _require_valid_voucher(state: dict[str, Any], code: str, table_no: str, seat_no: int) -> dict[str, Any]:
    voucher = _voucher(state, code)
    if voucher is None:
        raise MealReleaseError(f"凭证 {code} 不存在")
    if voucher["table_no"] != table_no or voucher["seat_no"] != seat_no:
        raise MealReleaseError(f"凭证 {code} 不属于{table_no}桌{seat_no}号位")
    if voucher["status"] != "有效":
        raise MealReleaseError(f"凭证 {code} 状态为{voucher['status']}，对应席位的旧临时单不能再领取")
    if voucher.get("used"):
        raise MealReleaseError(f"凭证 {code} 已核销，一份凭证只能使用一次")
    return voucher


def _seat_allergies(table: dict[str, Any], seat_no: int) -> list[str]:
    return list(_seat(table, seat_no).get("allergies", []))


def _shared_dish(table: dict[str, Any], dish_id: str) -> dict[str, Any]:
    for dish in table["dishes"]:
        if dish["dish_id"] == dish_id and dish["kind"] == "shared":
            return dish
    raise MealReleaseError(f"{table['table_no']}桌没有共用菜 {dish_id}")


def _box(state: dict[str, Any], box_id: str) -> dict[str, Any]:
    for box in state["boxes"]:
        if box["box_id"] == box_id:
            return box
    raise MealReleaseError(f"密封餐 {box_id} 不存在")


def _next_delivery_id(state: dict[str, Any]) -> int:
    return max((event["id"] for event in state["deliveries"]), default=0) + 1


def _append_delivery(state: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """送达台账只允许追加，不允许修改或删除既有记录。"""
    event = {"id": _next_delivery_id(state), **payload}
    state["deliveries"].append(event)
    return event


def build_initial_state(now: int) -> dict[str, Any]:
    """构造题目给定的开局状态。

    6 桌共六席；两份独立份餐已实际送达 1、2 号位（台账不可变）；
    原花生拼盘待上；7 桌宾客已请求密封餐、尚未安排。
    """
    tables = [
        {
            "table_no": "6",
            "merge_wait": False,
            "seats": [
                {"seat_no": no, "allergies": [], "consents": {"sealed": no >= 3}, "guest": f"6桌{no}号宾客"}
                for no in range(1, 7)
            ],
            "dishes": [
                {
                    "dish_id": "P-01",
                    "kind": "shared",
                    "name": "原花生拼盘",
                    "allergens": ["花生"],
                    "status": "待上",
                    "replacement_for": None,
                    "kitchen_confirmed_at": None,
                }
            ],
        },
        {
            "table_no": "7",
            "merge_wait": False,
            "seats": [
                {"seat_no": 1, "allergies": [], "consents": {"sealed": True}, "guest": "7桌密封餐请求宾客"}
            ],
            "dishes": [],
        },
    ]
    boxes = [
        {
            "box_id": f"B-{idx:02d}",
            "allergens": [],
            "status": "已送达",
            "table_no": "6",
            "seat_no": idx,
            "note": "开局已实际送达的独立份餐",
        }
        for idx in (1, 2)
    ]
    vouchers: list[dict[str, Any]] = []
    for idx in (1, 2):
        vouchers.append({
            "code": f"V6-{idx}-INI",
            "table_no": "6",
            "seat_no": idx,
            "scope": "independent",
            "ref_id": f"B-{idx:02d}",
            "status": "已核销",
            "used": True,
            "kind": "初始凭证",
        })
    for idx in range(3, 7):
        vouchers.append({
            "code": f"V6-{idx}-TMP",
            "table_no": "6",
            "seat_no": idx,
            "scope": "independent",
            "ref_id": None,
            "status": "有效",
            "used": False,
            "kind": "临时单",
        })
    vouchers.append({
        "code": "V7-1-TMP",
        "table_no": "7",
        "seat_no": 1,
        "scope": "independent",
        "ref_id": None,
        "status": "有效",
        "used": False,
        "kind": "临时单",
    })
    deliveries = [
        {
            "id": idx,
            "at": now - 1800,
            "table_no": "6",
            "seat_no": idx,
            "scope": "independent",
            "ref_id": f"B-{idx:02d}",
            "name": "独立份餐",
            "voucher_code": f"V6-{idx}-INI",
            "source": "开局送达",
        }
        for idx in (1, 2)
    ]
    return {
        "clock": now,
        "tables": tables,
        "boxes": boxes,
        "vouchers": vouchers,
        "deliveries": deliveries,
        "scan_log": [],
        "receipts": [],
    }


class MealReleaseService:
    """分餐放行核验：所有写操作在一个 store 事务内完成并落库。"""

    MODULE = MODULE
    ENTITY = "分餐放行单"

    # ---- 存储与时钟 -------------------------------------------------
    def _state(self) -> dict[str, Any]:
        rows = store.rows(MODULE)
        if not rows:
            raise MealReleaseError("分餐放行单尚未初始化")
        return rows[0]

    def ensure_initialized(self, now: int | None = None) -> dict[str, Any]:
        rows = store.rows(MODULE)
        if rows:
            return rows[0]
        with store.edit(MODULE):
            fresh = build_initial_state(now if now is not None else 0)
            store.rows(MODULE).append(fresh)
            return fresh

    def reset(self, now: int = 0) -> dict[str, Any]:
        """测试/演示用：回到题目开局。"""
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            rows.clear()
            fresh = build_initial_state(now)
            rows.append(fresh)
            return deepcopy(fresh)

    def advance_clock(self, seconds: int) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            if seconds < 0:
                raise MealReleaseError("时钟只能向前推进")
            state["clock"] += seconds
            return {"clock": state["clock"]}

    def snapshot(self) -> dict[str, Any]:
        return deepcopy(self._state())

    # ---- 忌口补报（宾客名册 → 餐饮分餐） -----------------------------
    def report_allergy(self, table_no: str, seat_no: int, allergen: str) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            seat = _seat(table, seat_no)
            allergen = allergen.strip()
            if not allergen:
                raise MealReleaseError("忌口过敏原不能为空")

            already = allergen in seat["allergies"]
            if not already:
                seat["allergies"].append(allergen)

            # 共用菜核验范围是整桌：只要该过敏席仍可能拿到，原拼盘立即停发，
            # 且不得按原拼盘给这张桌子增加新一份。
            stopped: list[str] = []
            for dish in table["dishes"]:
                if dish["kind"] != "shared":
                    continue
                if allergen in dish["allergens"] and dish["status"] in ("待上", "放行"):
                    dish["status"] = "停发"
                    stopped.append(dish["dish_id"])

            # 晚报必须让该席旧临时单失效；已核销凭证（对应已送达份数）保持不动，
            # 送达台账也绝不回改。
            invalidated: list[str] = []
            for voucher in state["vouchers"]:
                if (voucher["table_no"] == table_no and voucher["seat_no"] == seat_no
                        and voucher["status"] == "有效" and not voucher.get("used")):
                    voucher["status"] = "作废"
                    voucher["invalid_reason"] = f"补报{allergen}忌口后旧临时单失效"
                    invalidated.append(voucher["code"])

            # 给该席补发一张密封餐安全凭证。
            new_code = f"V{table_no}-{seat_no}-SAFE-{len(state['vouchers']) + 1:03d}"
            new_voucher = {
                "code": new_code,
                "table_no": table_no,
                "seat_no": seat_no,
                "scope": "independent",
                "ref_id": None,
                "status": "有效",
                "used": False,
                "kind": "忌口补报换发凭证",
            }
            state["vouchers"].append(new_voucher)

            return {
                "table_no": table_no,
                "seat_no": seat_no,
                "allergen": allergen,
                "already_declared": already,
                "stopped_shared_dishes": stopped,
                "invalidated_vouchers": invalidated,
                "issued_voucher": new_code,
                "preserved_deliveries": [
                    event["id"] for event in state["deliveries"]
                    if event["table_no"] == table_no and event["seat_no"] == seat_no
                ],
            }

    # ---- 凭证扫描 ---------------------------------------------------
    def scan_voucher(self, code: str) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            voucher = _voucher(state, code)
            if voucher is None:
                raise MealReleaseError(f"凭证 {code} 不存在")
            ok = voucher["status"] == "有效" and not voucher.get("used")
            result = {
                "code": code,
                "table_no": voucher["table_no"],
                "seat_no": voucher["seat_no"],
                "scope": voucher["scope"],
                "status": voucher["status"],
                "used": bool(voucher.get("used")),
                "accepted": ok,
                "reason": "可放行" if ok else f"凭证{voucher['status']}或已核销，拒绝放行",
            }
            state["scan_log"].append({"at": state["clock"], **result})
            return result

    # ---- 厨房备餐：密封餐入库 / 共用菜安全确认 -----------------------
    def kitchen_prepare_sealed(self, box_id: str, allergens: list[str], qty: int) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            if any(box["box_id"] == box_id for box in state["boxes"]):
                raise MealReleaseError(f"密封餐 {box_id} 已登记")
            created: list[str] = []
            for index in range(qty):
                unique_id = box_id if qty == 1 else f"{box_id}-{index + 1}"
                state["boxes"].append({
                    "box_id": unique_id,
                    "allergens": list(allergens),
                    "status": "在库待领",
                    "table_no": None,
                    "seat_no": None,
                    "note": "厨房确认不接触忌口食材的独立密封餐",
                })
                created.append(unique_id)
            return {"created": created, "allergens": list(allergens)}

    def kitchen_confirm_shared(
        self, table_no: str, dish_id: str, replacement_name: str, allergens: list[str]
    ) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            original = _shared_dish(table, dish_id)
            if original["status"] != "停发":
                raise MealReleaseError(
                    f"原菜 {dish_id} 当前为{original['status']}，只有停发的拼盘才走替代确认流程"
                )
            # 替代菜必须对全桌安全，否则不能进入等待放行。
            for seat in table["seats"]:
                hit = [a for a in allergens if a in seat.get("allergies", [])]
                if hit:
                    raise MealReleaseError(
                        f"替代菜仍含{ '、'.join(hit) }，{seat['seat_no']}号位忌口未解除，不能确认"
                    )
            replacement_id = f"{dish_id}-R"
            if any(d["dish_id"] == replacement_id for d in table["dishes"]):
                raise MealReleaseError(f"替代菜 {replacement_id} 已确认，请勿重复出单")
            table["dishes"].append({
                "dish_id": replacement_id,
                "kind": "shared",
                "name": replacement_name,
                "allergens": list(allergens),
                "status": "等待计时",
                "replacement_for": dish_id,
                "kitchen_confirmed_at": state["clock"],
            })
            return {
                "table_no": table_no,
                "replacement_id": replacement_id,
                "name": replacement_name,
                "allergens": list(allergens),
                "confirmed_at": state["clock"],
                "release_after": state["clock"] + SHARED_RELEASE_WAIT_SECONDS,
                "wait_seconds": SHARED_RELEASE_WAIT_SECONDS,
            }

    # ---- 独立份餐：逐席领取 ----------------------------------------
    def claim_sealed(self, table_no: str, seat_no: int, voucher_code: str) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            seat = _seat(table, seat_no)
            voucher = _require_valid_voucher(state, voucher_code, table_no, seat_no)
            if voucher["scope"] != "independent":
                raise MealReleaseError(f"凭证 {voucher_code} 不是独立份餐凭证")
            if not seat.get("consents", {}).get("sealed"):
                raise MealReleaseError(f"{table_no}桌{seat_no}号位尚未同意领取密封餐")
            allergies = _seat_allergies(table, seat_no)

            # 已送达/已锁定的餐盒不能再分配；选择对该席安全的在库餐盒。
            candidates = [
                box for box in state["boxes"]
                if box["status"] == "在库待领"
                and not any(a in allergies for a in box["allergens"])
            ]
            if not candidates:
                voucher["status"] = "等待"
                voucher["invalid_reason"] = "暂无对该席安全的在库密封餐"
                return {
                    "accepted": False,
                    "table_no": table_no,
                    "seat_no": seat_no,
                    "reason": "三份安全密封餐已分完，该席继续等待厨房补餐",
                    "voucher_status": "等待",
                }
            box = sorted(candidates, key=lambda item: item["box_id"])[0]
            box["status"] = "已送达"
            box["table_no"] = table_no
            box["seat_no"] = seat_no
            voucher["status"] = "已核销"
            voucher["used"] = True
            voucher["ref_id"] = box["box_id"]
            event = _append_delivery(state, {
                "at": state["clock"],
                "table_no": table_no,
                "seat_no": seat_no,
                "scope": "independent",
                "ref_id": box["box_id"],
                "name": "不接触花生的独立密封餐",
                "voucher_code": voucher_code,
                "source": "分餐放行领取",
            })
            return {
                "accepted": True,
                "table_no": table_no,
                "seat_no": seat_no,
                "box_id": box["box_id"],
                "delivery_id": event["id"],
            }

    # ---- 整桌共用菜：到点整桌放行 ----------------------------------
    def release_shared(self, table_no: str, replacement_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            dish = _shared_dish(table, replacement_id)
            if dish.get("replacement_for") is None:
                raise MealReleaseError("共用菜放行只接受厨房确认过的安全替代菜，原拼盘维持停发")
            # 整桌范围复核：任一席位仍忌口则整桌不放行。
            blocked_by: list[int] = []
            for seat in table["seats"]:
                if any(a in seat.get("allergies", []) for a in dish["allergens"]):
                    blocked_by.append(seat["seat_no"])
            if blocked_by:
                raise MealReleaseError(
                    f"{'、'.join(map(str, blocked_by))}号位仍有忌口，整桌共用菜不能放行"
                )
            confirmed_at = dish["kitchen_confirmed_at"]
            elapsed = state["clock"] - confirmed_at
            if elapsed < SHARED_RELEASE_WAIT_SECONDS:
                dish["status"] = "等待计时"
                raise MealReleaseError(
                    f"安全共用菜还需等待 {SHARED_RELEASE_WAIT_SECONDS - elapsed} 秒，厨房确认后须满 5 分钟"
                )
            dish["status"] = "整桌放行"

            # 共用菜按整桌范围送达：每个实际席位一条台账、一份独立凭证分别核销。
            seat_events: list[int] = []
            for seat in table["seats"]:
                code = f"V{table_no}-{seat['seat_no']}-SHARED-{len(state['vouchers']) + 1:03d}"
                state["vouchers"].append({
                    "code": code,
                    "table_no": table_no,
                    "seat_no": seat["seat_no"],
                    "scope": "shared",
                    "ref_id": replacement_id,
                    "status": "已核销",
                    "used": True,
                    "kind": "整桌共用菜凭证",
                })
                event = _append_delivery(state, {
                    "at": state["clock"],
                    "table_no": table_no,
                    "seat_no": seat["seat_no"],
                    "scope": "shared",
                    "ref_id": replacement_id,
                    "name": dish["name"],
                    "voucher_code": code,
                    "source": "整桌放行",
                })
                seat_events.append(event["id"])
            return {
                "table_no": table_no,
                "dish_id": replacement_id,
                "name": dish["name"],
                "scope": "整桌六席",
                "delivery_ids": seat_events,
                "original_dish": dish["replacement_for"],
                "original_status": "停发（未增加新一份原菜）",
            }

    # ---- 传菜凭证签发（回执核销用，原菜/替代菜分别签发） -------------
    def issue_voucher(
        self, table_no: str, seat_no: int, scope: str, ref_id: str,
        kind: str = "传菜回执凭证",
    ) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            _seat(table, seat_no)
            if scope not in ("independent", "shared"):
                raise MealReleaseError("凭证范围只能是 independent 或 shared")
            code = f"V{table_no}-{seat_no}-RC-{len(state['vouchers']) + 1:03d}"
            voucher = {
                "code": code,
                "table_no": table_no,
                "seat_no": seat_no,
                "scope": scope,
                "ref_id": ref_id,
                "status": "有效",
                "used": False,
                "kind": kind,
            }
            state["vouchers"].append(voucher)
            return deepcopy(voucher)

    # ---- 传菜员回执：一次只核销一个实际席位的同一份菜 ---------------
    def runner_receipt(
        self, table_no: str, seat_no: int, dish_ref: str, voucher_code: str
    ) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            _seat(table, seat_no)
            voucher = _require_valid_voucher(state, voucher_code, table_no, seat_no)
            if voucher["ref_id"] != dish_ref:
                raise MealReleaseError(
                    f"凭证 {voucher_code} 对应 {voucher['ref_id']}，与回执菜品 {dish_ref} 不一致"
                )
            # 同一席位同一份菜只能核销一次；替代菜与原菜 ref_id 不同，天然分别核销。
            duplicate = next(
                (r for r in state["receipts"]
                 if r["table_no"] == table_no and r["seat_no"] == seat_no and r["dish_ref"] == dish_ref),
                None,
            )
            if duplicate:
                raise MealReleaseError(
                    f"{table_no}桌{seat_no}号位的 {dish_ref} 已由回执 {duplicate['receipt_no']} 核销，不能重复核销"
                )
            receipt_no = f"R-{len(state['receipts']) + 1:03d}"
            record = {
                "receipt_no": receipt_no,
                "at": state["clock"],
                "table_no": table_no,
                "seat_no": seat_no,
                "dish_ref": dish_ref,
                "voucher_code": voucher_code,
                "scope": voucher["scope"],
            }
            state["receipts"].append(record)
            voucher["status"] = "已核销"
            voucher["used"] = True
            return record

    # ---- 合桌等待 ---------------------------------------------------
    def mark_merge_wait(self, table_no: str, waiting: bool = True) -> dict[str, Any]:
        with store.edit(MODULE):
            state = self._state()
            table = _find_table(state, table_no)
            table["merge_wait"] = waiting
            return {"table_no": table_no, "merge_wait": waiting}

    # ---- 接待核对：分餐单、实际领餐人、上菜范围、台账对账 -----------
    def reconcile(self) -> dict[str, Any]:
        state = self._state()
        box_view = []
        for box in state["boxes"]:
            box_view.append({
                "box_id": box["box_id"],
                "allergens": box["allergens"],
                "status": box["status"],
                "table_no": box["table_no"],
                "seat_no": box["seat_no"],
            })

        tables: list[dict[str, Any]] = []
        for table in state["tables"]:
            seat_view = []
            for seat in table["seats"]:
                delivered = [
                    {
                        "delivery_id": event["id"],
                        "scope": event["scope"],
                        "ref_id": event["ref_id"],
                        "name": event["name"],
                        "at": event["at"],
                    }
                    for event in state["deliveries"]
                    if event["table_no"] == table["table_no"] and event["seat_no"] == seat["seat_no"]
                ]
                active_vouchers = [
                    v["code"] for v in state["vouchers"]
                    if v["table_no"] == table["table_no"] and v["seat_no"] == seat["seat_no"]
                    and v["status"] == "有效"
                ]
                seat_view.append({
                    "seat_no": seat["seat_no"],
                    "allergies": seat.get("allergies", []),
                    "sealed_consent": seat.get("consents", {}).get("sealed", False),
                    "active_vouchers": active_vouchers,
                    "deliveries": delivered,
                })
            tables.append({
                "table_no": table["table_no"],
                "merge_wait": table["merge_wait"],
                "seats": seat_view,
                "dishes": [
                    {
                        "dish_id": d["dish_id"],
                        "name": d["name"],
                        "kind": d["kind"],
                        "allergens": d["allergens"],
                        "status": d["status"],
                        "replacement_for": d.get("replacement_for"),
                    }
                    for d in table["dishes"]
                ],
            })

        delivered_independent = [
            {
                "delivery_id": event["id"],
                "table_no": event["table_no"],
                "seat_no": event["seat_no"],
                "ref_id": event["ref_id"],
                "source": event["source"],
            }
            for event in state["deliveries"] if event["scope"] == "independent"
        ]
        pending_tables = sorted(
            {
                v["table_no"] for v in state["vouchers"]
                if v["status"] in ("有效", "等待") and v["scope"] == "independent"
                and not any(
                    e["table_no"] == v["table_no"] and e["seat_no"] == v["seat_no"]
                    and e["scope"] == "independent" and e["source"] != "开局送达"
                    for e in state["deliveries"]
                )
            }
        )
        return {
            "clock": state["clock"],
            "tables": tables,
            "boxes": box_view,
            "vouchers": deepcopy(state["vouchers"]),
            "delivery_ledger": deepcopy(state["deliveries"]),
            "receipts": deepcopy(state["receipts"]),
            "scan_log": deepcopy(state["scan_log"]),
            "summary": {
                "delivered_independent": delivered_independent,
                "delivered_count": len(delivered_independent),
                "pending_tables": pending_tables,
                "ledger_total": len(state["deliveries"]),
                "receipt_count": len(state["receipts"]),
            },
        }


meal_release_service = MealReleaseService()

"""分餐放行核验接口：忌口补报、凭证扫描、厨房确认、逐席领取、整桌放行、回执核销、接待对账。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.meal_release import MealReleaseError, meal_release_service

router = APIRouter(prefix="/api/meal-release", tags=["分餐放行核验"])


class ApiResult(BaseModel):
    ok: bool
    message: str
    data: dict[str, Any] | None = None


class AllergyPayload(BaseModel):
    table_no: str
    seat_no: int
    allergen: str


class ScanPayload(BaseModel):
    code: str


class SealedPreparePayload(BaseModel):
    box_id: str
    allergens: list[str] = Field(default_factory=list)
    qty: int = Field(default=1, ge=1)


class SharedConfirmPayload(BaseModel):
    table_no: str
    dish_id: str
    replacement_name: str
    allergens: list[str] = Field(default_factory=list)


class ClaimPayload(BaseModel):
    table_no: str
    seat_no: int
    voucher_code: str


class ReleasePayload(BaseModel):
    table_no: str
    replacement_id: str


class ReceiptPayload(BaseModel):
    table_no: str
    seat_no: int
    dish_ref: str
    voucher_code: str


class MergeWaitPayload(BaseModel):
    table_no: str
    waiting: bool = True


class VoucherPayload(BaseModel):
    table_no: str
    seat_no: int
    scope: str
    ref_id: str


class ClockPayload(BaseModel):
    seconds: int = Field(ge=0)


def _run(operation, *args, **kwargs) -> ApiResult:
    try:
        data = operation(*args, **kwargs)
    except MealReleaseError as exc:
        return ApiResult(ok=False, message=str(exc))
    return ApiResult(ok=True, message="操作完成", data=data)


@router.post("/reset", response_model=ApiResult)
def reset(payload: ClockPayload | None = None) -> ApiResult:
    now = payload.seconds if payload else 0
    return _run(meal_release_service.reset, now)


@router.get("/snapshot", response_model=ApiResult)
def snapshot() -> ApiResult:
    try:
        meal_release_service.ensure_initialized()
        data = meal_release_service.snapshot()
    except MealReleaseError as exc:
        return ApiResult(ok=False, message=str(exc))
    return ApiResult(ok=True, message="操作完成", data=data)


@router.post("/clock", response_model=ApiResult)
def advance_clock(payload: ClockPayload) -> ApiResult:
    return _run(meal_release_service.advance_clock, payload.seconds)


@router.post("/allergy", response_model=ApiResult)
def report_allergy(payload: AllergyPayload) -> ApiResult:
    return _run(
        meal_release_service.report_allergy,
        payload.table_no, payload.seat_no, payload.allergen,
    )


@router.post("/scan", response_model=ApiResult)
def scan_voucher(payload: ScanPayload) -> ApiResult:
    return _run(meal_release_service.scan_voucher, payload.code)


@router.post("/kitchen/sealed", response_model=ApiResult)
def prepare_sealed(payload: SealedPreparePayload) -> ApiResult:
    return _run(
        meal_release_service.kitchen_prepare_sealed,
        payload.box_id, payload.allergens, payload.qty,
    )


@router.post("/kitchen/shared", response_model=ApiResult)
def confirm_shared(payload: SharedConfirmPayload) -> ApiResult:
    return _run(
        meal_release_service.kitchen_confirm_shared,
        payload.table_no, payload.dish_id, payload.replacement_name, payload.allergens,
    )


@router.post("/claim", response_model=ApiResult)
def claim_sealed(payload: ClaimPayload) -> ApiResult:
    return _run(
        meal_release_service.claim_sealed,
        payload.table_no, payload.seat_no, payload.voucher_code,
    )


@router.post("/release-shared", response_model=ApiResult)
def release_shared(payload: ReleasePayload) -> ApiResult:
    return _run(
        meal_release_service.release_shared,
        payload.table_no, payload.replacement_id,
    )


@router.post("/receipt", response_model=ApiResult)
def runner_receipt(payload: ReceiptPayload) -> ApiResult:
    return _run(
        meal_release_service.runner_receipt,
        payload.table_no, payload.seat_no, payload.dish_ref, payload.voucher_code,
    )


@router.post("/merge-wait", response_model=ApiResult)
def merge_wait(payload: MergeWaitPayload) -> ApiResult:
    return _run(meal_release_service.mark_merge_wait, payload.table_no, payload.waiting)


@router.post("/voucher", response_model=ApiResult)
def issue_voucher(payload: VoucherPayload) -> ApiResult:
    return _run(
        meal_release_service.issue_voucher,
        payload.table_no, payload.seat_no, payload.scope, payload.ref_id,
    )


@router.get("/reconcile", response_model=ApiResult)
def reconcile() -> ApiResult:
    meal_release_service.ensure_initialized()
    return _run(meal_release_service.reconcile)

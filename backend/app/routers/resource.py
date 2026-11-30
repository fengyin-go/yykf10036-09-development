"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

固定路径（实耗核对回执、材料可领用量、验收预占/撤销、领用分配）必须注册在
``/{module}/{entry_id}`` 动态路径之前，否则会被动态路径抢先匹配。
"""
from __future__ import annotations

import csv
import inspect
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.schemas import (
    AcceptancePayload,
    ActionPayload,
    ActionResult,
    EntryPayload,
    PageResult,
    RequisitionPayload,
)
from app.services import service_for

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


# ----- 实耗核对回执（固定路径，先于动态路径注册） -----------------------
@router.get("/treatment/receipts", response_model=dict)
def list_treatment_receipts(
    treatment_id: int | None = Query(default=None),
    material_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    """回执列表：馆员刷新后能看到已验收的用量和对应的扣减依据。"""
    service = require_service("treatment")
    rows = service.list_receipts(treatment_id=treatment_id, material_id=material_id, status=status)
    return {"items": rows, "total": len(rows)}


@router.get("/treatment/receipts/{receipt_id}", response_model=dict)
def get_treatment_receipt(receipt_id: str) -> dict[str, Any]:
    """按回执编号找回第一次的扣减依据，重复提交或刷新后都能对上。"""
    service = require_service("treatment")
    receipt = service.get_receipt(receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"实耗核对回执 {receipt_id} 不存在")
    material = require_service("material").get_entry(int(receipt.get("material_id", 0)))
    receipt["material_remaining"] = int((material or {}).get("现存数量", 0))
    return receipt


@router.post("/treatment/receipts/{receipt_id}/revoke", response_model=dict)
def revoke_receipt(receipt_id: str, payload: AcceptancePayload) -> dict[str, Any]:
    """撤销未发生的扣量：验收失败且不能继续办结时释放预占。"""
    service = require_service("treatment")
    result = service.revoke_receipt(
        receipt_id, idempotency_key=payload.idempotency_key, reason=payload.reason or "")
    if not result.get("ok"):
        return JSONResponse(status_code=409, content={"ok": False, "message": result.get("message", "撤销失败")})
    return result


@router.get("/treatment/{entry_id}/receipts", response_model=dict)
def treatment_receipts(entry_id: int) -> dict[str, Any]:
    """实施页验收详情：已验收用量、待确认预占和全部回执。"""
    service = require_service("treatment")
    result = service.receipts_for_treatment(entry_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message", "实施记录不存在"))
    return result


@router.post("/treatment/{entry_id}/acceptance", response_model=dict)
def begin_acceptance(entry_id: int, payload: AcceptancePayload) -> dict[str, Any]:
    """验收保存前先占量：返回待确认回执，保存中断时可据此恢复或撤销。"""
    service = require_service("treatment")
    result = service.begin_acceptance(
        entry_id,
        consumed_quantity=payload.consumed_quantity if payload.consumed_quantity is not None else payload.quantity,
        material_id=payload.material_id,
        idempotency_key=payload.idempotency_key,
    )
    if not result.get("ok"):
        return JSONResponse(status_code=409, content={"ok": False, "message": result.get("message", "预占失败")})
    return result


@router.post("/treatment/{entry_id}/revoke", response_model=dict)
def revoke_treatment(entry_id: int, payload: AcceptancePayload) -> dict[str, Any]:
    """按实施记录撤销本次验收的实耗，库房可据此办理下一笔。"""
    service = require_service("treatment")
    result = service.revoke_treatment(
        entry_id, idempotency_key=payload.idempotency_key, reason=payload.reason or "")
    if not result.get("ok"):
        return JSONResponse(status_code=409, content={"ok": False, "message": result.get("message", "撤销失败")})
    return result


# ----- 材料页：可领用量与领用分配（固定路径，先于动态路径注册） ---------
@router.get("/material/{entry_id}/availability", response_model=dict)
def material_availability(entry_id: int) -> dict[str, Any]:
    """材料页当前尚可领用的余量 + 实耗核对依据。"""
    service = require_service("material")
    result = service.availability(entry_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message", "材料不存在"))
    return result


@router.get("/material/{entry_id}/requisitions", response_model=dict)
def material_requisitions(entry_id: int) -> dict[str, Any]:
    """材料页的领用分配记录，库房刷新后核对下一笔是否落到该批。"""
    service = require_service("material")
    rows = service.list_requisitions(entry_id)
    return {"items": rows, "total": len(rows)}


@router.post("/material/{entry_id}/requisitions", response_model=dict)
def allocate_material(entry_id: int, payload: RequisitionPayload) -> dict[str, Any]:
    """库房办理下一笔领料：按实耗回执扣减后的可领用量判断能否分配该批。"""
    service = require_service("material")
    try:
        amount = int(str(payload.quantity).strip())
    except (TypeError, ValueError):
        return JSONResponse(status_code=422, content={"ok": False, "message": "领用数量必须为整数"})
    result = service.allocate_requisition(
        entry_id,
        amount,
        requester=payload.requester or "",
        idempotency_key=payload.idempotency_key,
        purpose=payload.purpose or "",
    )
    if not result.get("ok"):
        # 409 表示当前可领用量不足，答复里带上余量和回执依据，库房可直接据此回话。
        return JSONResponse(status_code=409, content=result)
    return result


# ----- 通用动态路径（必须放在固定路径之后） -----------------------------
@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    kwargs = {
        "consumed_quantity": payload.consumed_quantity if payload.consumed_quantity is not None else payload.quantity,
        "material_id": payload.material_id,
        "receipt_id": payload.receipt_id,
        "idempotency_key": payload.idempotency_key,
    }
    parameters = inspect.signature(service.run_action).parameters
    if not any(param.kind is inspect.Parameter.VAR_KEYWORD for param in parameters.values()):
        # 只有识别实耗核对参数的模块才接收这些字段，其余模块保持原动作签名。
        kwargs = {key: value for key, value in kwargs.items() if key in parameters}
    entry, message = service.run_action(entry_id, payload.action.strip(), **kwargs)
    receipt = None
    if entry is not None:
        receipt = entry.pop("_receipt", None)
    return ActionResult(ok=entry is not None, message=message, entry=entry, receipt=receipt)


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry

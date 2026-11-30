"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    receipt: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 实耗核对参数：验收时确认实际用量、指定批次、沿用回执或幂等键。
    consumed_quantity: Any | None = None
    quantity: Any | None = None
    material_id: int | None = None
    receipt_id: str | None = None
    idempotency_key: str | None = None
    requester: str | None = None
    purpose: str | None = None
    reason: str | None = None


class AcceptancePayload(BaseModel):
    """验收保存前占量，返回可恢复的待确认回执。"""

    consumed_quantity: Any | None = None
    quantity: Any | None = None
    material_id: int | None = None
    idempotency_key: str | None = None
    reason: str | None = None


class RequisitionPayload(BaseModel):
    """库房领用分配：按实耗回执扣减后的可领用量判断能否落批。"""

    quantity: Any | None = None
    requester: str = ""
    purpose: str = ""
    idempotency_key: str | None = None

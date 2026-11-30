"""材料领域服务：库存、实耗扣减、领用分配都以实耗核对回执为依据。

* 验收占用/扣减走 ``consume_for_treatment``，只有“这次验收对应的批次”才能扣；
  检查余量和扣减在同一把仓库锁里完成，余量不会为负。
* ``release_quantity`` 用于撤销未发生的扣量，把预占释放回批次。
* ``allocate_requisition`` 是库房领料入口：下一笔能不能分配这一批，先看回执
  已经扣掉多少、当前可领用多少，再给出明确答复。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class MaterialService(BaseModuleService):
    MODULE = "material"
    ENTITY = "材料"
    OPERATION_TERM = "审核领用"
    LIST_FIELDS = ["材料名称", "规格型号", "供应商", "批次号", "入库日期", "现存数量", "材料状态", "备注说明"]
    REQUIRED_FIELDS = ["材料名称", "规格型号", "供应商"]
    STATUS_ORDER = ["草稿", "待审核", "已入库", "已领用"]
    ACTION_RULES = {"审核领用": "已入库", "退库处理": "草稿", "标记消耗": "已领用"}
    NEGATIVE_ACTIONS = []

    LOW_STOCK_THRESHOLD = 5

    # ----- 查询 ---------------------------------------------------------
    def check_low_stock(self) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if row.get("status") == "已入库" and int(row.get("现存数量", 0)) < self.LOW_STOCK_THRESHOLD]

    def vendor_breakdown(self) -> dict[str, int]:
        rows = store.rows(self.MODULE)
        bd: dict[str, int] = {}
        for row in rows:
            v = row.get("供应商", "未知")
            bd[v] = bd.get(v, 0) + 1
        return dict(sorted(bd.items(), key=lambda kv: -kv[1]))

    def get_materials_for_plan(self, relic_name: str) -> dict[str, Any]:
        plan_rows = store.rows("restoration_plan")
        approved = [p for p in plan_rows if p.get("文物名称") == relic_name and p.get("status") == "已批准"]
        if not approved:
            return {"status": "no_approved_plan", "materials": []}
        mat_rows = store.rows(self.MODULE)
        available = [m for m in mat_rows if m.get("status") == "已入库"]
        return {"status": "available", "plan": approved[0].get("方案编号"),
                "materials": [(m.get("材料名称"), int(m.get("现存数量", 0))) for m in available]}

    def available_quantity(self, material_id: int) -> int:
        """当前尚可领用的数量（验收预占已经从现存数量里扣掉）。"""
        with store.lock:
            entry = store.find(self.MODULE, material_id)
            return int(entry.get("现存数量", 0)) if entry else 0

    def receipt_basis(self, material_id: int) -> dict[str, Any]:
        """汇总该批次的实耗核对依据：已验收扣减、待确认预占、最近回执。"""
        accepted = [
            row for row in store.receipts_for_material(material_id)
            if row.get("status") == "已生效"
        ]
        pending = [
            row for row in store.receipts_for_material(material_id)
            if row.get("status") == "待确认"
        ]
        # 撤销过的回执不再作为扣减依据，但保留在流水里可在实施页追溯。
        active_receipts = accepted + pending
        return {
            "accepted_quantity": sum(int(row.get("quantity", 0)) for row in accepted),
            "pending_quantity": sum(int(row.get("quantity", 0)) for row in pending),
            "accepted_receipts": [row.get("receipt_id") for row in accepted],
            "pending_receipts": [row.get("receipt_id") for row in pending],
            "receipts": [dict(row) for row in active_receipts],
        }

    def availability(self, material_id: int) -> dict[str, Any]:
        """材料页的“尚可领用余量 + 扣减依据”，馆员刷新后可直接核对。"""
        with store.lock:
            entry = store.find(self.MODULE, material_id)
            if entry is None:
                return {"ok": False, "message": f"材料 {material_id} 不存在"}
            basis = self.receipt_basis(material_id)
            allocated = sum(
                int(item.get("quantity", 0))
                for item in store.requisitions_for_material(material_id)
                if item.get("status") == "已分配"
            )
            return {
                "ok": True,
                "material_id": material_id,
                "material": entry.get("材料名称", ""),
                "batch": entry.get("批次号", ""),
                "status": entry.get("status"),
                "on_hand": int(entry.get("现存数量", 0)),
                "available_quantity": int(entry.get("现存数量", 0)),
                **basis,
                "requisition_quantity": allocated,
            }

    # ----- 扣减 / 释放 --------------------------------------------------
    def consume_for_treatment(
        self,
        material_id: int,
        quantity: int,
        *,
        treatment_id: int | None = None,
        receipt_no: str | None = None,
    ) -> dict[str, Any]:
        """验收扣量：批次必须已入库，余量不足直接拒绝，绝不允许扣成负数。"""
        with store.lock:
            entry = store.find(self.MODULE, material_id)
            if entry is None:
                return {"ok": False, "message": f"材料 {material_id} 不存在"}
            if entry.get("status") != "已入库":
                return {"ok": False, "message": f"材料 {entry.get('材料名称', material_id)} 未入库，不能扣减"}
            if quantity <= 0:
                return {"ok": False, "message": "实耗数量必须为正整数"}
            current = int(entry.get("现存数量", 0))
            if current < quantity:
                return {
                    "ok": False,
                    "message": f"{entry.get('材料名称', '材料')} 批次 {entry.get('批次号', material_id)} "
                               f"可领用 {current} 份，本次需要 {quantity} 份",
                    "available_quantity": current,
                    "confirmed_quantity": self.receipt_basis(material_id)["accepted_quantity"],
                }
            entry["现存数量"] = current - quantity
            if current - quantity < self.LOW_STOCK_THRESHOLD:
                entry["abnormal"] = True
            return {
                "ok": True,
                "material_id": material_id,
                "quantity": quantity,
                "available_quantity": current - quantity,
                "remaining": current - quantity,
                "treatment_id": treatment_id,
                "receipt_no": receipt_no,
            }

    def release_quantity(self, material_id: int, quantity: int) -> dict[str, Any]:
        """释放未发生的扣量（撤销回执），把数量还回批次。"""
        with store.lock:
            entry = store.find(self.MODULE, material_id)
            if entry is None:
                return {"ok": False, "message": f"材料 {material_id} 不存在"}
            if quantity < 0:
                return {"ok": False, "message": "释放数量不能为负"}
            entry["现存数量"] = int(entry.get("现存数量", 0)) + quantity
            if int(entry["现存数量"]) >= self.LOW_STOCK_THRESHOLD:
                entry["abnormal"] = False
            return {"ok": True, "released": quantity, "available_quantity": int(entry["现存数量"])}

    def consume_material(self, entry_id: int, quantity: int) -> dict[str, Any]:
        result = self.consume_for_treatment(entry_id, quantity)
        if not result["ok"]:
            return {"ok": False, "message": result["message"]}
        return {"ok": True, "consumed": quantity, "remaining": result["remaining"]}

    # ----- 领用分配 -----------------------------------------------------
    def allocate_requisition(
        self,
        material_id: int,
        quantity: int,
        *,
        requester: str = "",
        idempotency_key: str | None = None,
        purpose: str = "",
    ) -> dict[str, Any]:
        """库房办理下一笔领料：按回执扣减后的余量判断能否分配该批。"""
        with store.lock:
            if idempotency_key:
                existing = store.requisition_by_key(idempotency_key)
                if existing is not None:
                    return {"ok": True, "reused": True, "requisition": dict(existing),
                            "message": f"重复提交已合并，沿用领用单 {existing['requisition_id']}"}

            entry = store.find(self.MODULE, material_id)
            if entry is None:
                return {"ok": False, "message": f"材料 {material_id} 不存在"}
            if quantity <= 0:
                return {"ok": False, "message": "领用数量必须为正整数"}
            if entry.get("status") != "已入库":
                return {"ok": False, "message": f"{entry.get('材料名称', '材料')} 未入库，不能分配领用"}

            basis = self.receipt_basis(material_id)
            available = int(entry.get("现存数量", 0))
            if available < quantity:
                reason = ""
                if basis["accepted_quantity"]:
                    reason = f"；该批已按实耗回执扣减 {basis['accepted_quantity']} 份"
                if basis["pending_quantity"]:
                    reason += f"，另有 {basis['pending_quantity']} 份验收预占待确认"
                return {
                    "ok": False,
                    "code": "insufficient",
                    "message": (
                        f"{entry.get('材料名称', '材料')} 批次 {entry.get('批次号', material_id)} "
                        f"可领用 {available} 份，本次申请 {quantity} 份，无法分配{reason}"
                    ),
                    "material_id": material_id,
                    "available_quantity": available,
                    "requested_quantity": quantity,
                    **basis,
                }

            entry["现存数量"] = available - quantity
            if available - quantity < self.LOW_STOCK_THRESHOLD:
                entry["abnormal"] = True
            else:
                entry["abnormal"] = False
            requisition = {
                "requisition_id": store.next_requisition_id(),
                "id": store._requisition_seq,
                "type": "材料领用分配",
                "material_id": material_id,
                "material": entry.get("材料名称", ""),
                "batch": entry.get("批次号", ""),
                "quantity": quantity,
                "requester": requester,
                "purpose": purpose,
                "status": "已分配",
                "receipt_basis": basis["accepted_receipts"],
                "accepted_quantity": basis["accepted_quantity"],
                "remaining_after": available - quantity,
                "idempotency_key": idempotency_key,
            }
            store.requisitions().append(requisition)
            if idempotency_key:
                store.index_requisition_key(idempotency_key, requisition["requisition_id"])
            return {
                "ok": True,
                "reused": False,
                "requisition": dict(requisition),
                "available_quantity": available - quantity,
                "message": (
                    f"{entry.get('材料名称', '材料')} 批次 {entry.get('批次号', material_id)} "
                    f"已分配 {quantity} 份，剩余可领用 {available - quantity} 份"
                ),
            }

    def list_requisitions(self, material_id: int) -> list[dict[str, Any]]:
        return [dict(item) for item in store.requisitions_for_material(material_id)]

    # ----- 列表/详情附加可领用量 ---------------------------------------
    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        for item in items:
            self._decorate(item)
        return items, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            self._decorate(entry)
        return entry

    def _decorate(self, row: dict[str, Any]) -> None:
        material_id = int(row.get("id", 0))
        basis = self.receipt_basis(material_id)
        row["可领用量"] = int(row.get("现存数量", 0))
        row["已验收扣减"] = basis["accepted_quantity"]
        row["待确认预占"] = basis["pending_quantity"]
        accepted = [r for r in store.receipts_for_material(material_id) if r.get("status") == "已生效"]
        row["实耗回执"] = accepted[-1]["receipt_id"] if accepted else ""

    def run_action(self, entry_id: int, action: str) -> tuple:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "标记消耗":
            if int(entry.get("现存数量", 0)) <= 0:
                return None, "材料储量为零不能标记消耗"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

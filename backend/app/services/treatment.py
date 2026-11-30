"""修复实施领域服务：验收即核对实耗，用回执统一实施页和材料页的扣减依据。

业务约束：

* 只有材料批次确实配给这次验收（批次号/材料名称能对上实施记录的使用材料）
  才允许扣量；配不上、数量不足或余量会变负一律拒绝，不能出现“验收成功但
  无材料依据”。
* 同一次验收的实耗重复提交只扣一次；用幂等键（或同一验收已生效回执）识别，
  重复提交返回第一次的回执。
* 验收保存中断时，先写入待确认回执并预占数量；如果这次验收最终失败且不能
  继续办结，撤销回执、释放预占，库房可以据此办理下一笔。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.material import MaterialService
from app.store import store

# 验收/确认完成都表示这单已经办结；返工要求会把单子重新打开。
ACCEPT_ACTIONS = ("验收记录", "确认完成")

RECEIPT_ACTIVE = "已生效"
RECEIPT_PENDING = "待确认"
RECEIPT_REVOKED = "已撤销"


def _to_quantity(value: Any) -> int | None:
    """把实耗数量解析成正整数；空值视为未提交，非法值返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = int(text)
    except ValueError:
        try:
            parsed = float(text)
        except ValueError:
            return None
        if parsed != int(parsed):
            return None
        number = int(parsed)
    return number if number > 0 else None


class TreatmentService(BaseModuleService):
    MODULE = "treatment"
    ENTITY = "实施记录"
    OPERATION_TERM = "验收记录"
    LIST_FIELDS = ["修复部位", "处理工艺", "使用材料", "操作人员", "操作日期", "前后对比", "实施状态", "备注说明"]
    REQUIRED_FIELDS = ["修复部位", "处理工艺", "使用材料"]
    STATUS_ORDER = ["草稿", "进行中", "待验收", "已验收"]
    ACTION_RULES = {"验收记录": "已验收", "返工要求": "进行中", "确认完成": "已验收"}
    NEGATIVE_ACTIONS = []

    # ----- 跨模块查询 ---------------------------------------------------
    def get_by_process(self, process: str) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if process in str(row.get("处理工艺", ""))]

    def get_material_usage(self, material_name: str) -> list[dict[str, Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if material_name in str(row.get("使用材料", ""))]

    def completion_rate(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        total = len(rows)
        completed = sum(1 for row in rows if row.get("status") == "已验收")
        return {"total": total, "completed": completed, "rate": round(completed/total*100, 1) if total else 0}

    def validate_materials_available(self, treatment_id: int) -> dict[str, Any]:
        entry = store.find(self.MODULE, treatment_id)
        if entry is None:
            return {"ok": False, "message": "实施记录不存在"}
        material = entry.get("使用材料", "")
        mat_rows = store.rows("material")
        matched = [m for m in mat_rows if material in str(m.get("材料名称", "")) and m.get("status") == "已入库"]
        quantity = sum(int(m.get("现存数量", 0)) for m in matched)
        return {"ok": quantity > 0, "available_quantity": quantity, "material": material}

    # ----- 列表/详情附加已验收用量 ---------------------------------------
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
        receipts = store.receipts_for_treatment(int(row.get("id", 0)))
        accepted = [r for r in receipts if r.get("status") == RECEIPT_ACTIVE]
        pending = [r for r in receipts if r.get("status") == RECEIPT_PENDING]
        row["已验收用量"] = sum(int(r.get("quantity", 0)) for r in accepted)
        row["待确认预占"] = sum(int(r.get("quantity", 0)) for r in pending)
        row["待办回执"] = pending[0]["receipt_id"] if pending else ""
        row["回执编号"] = accepted[-1]["receipt_id"] if accepted else row.get("回执编号", "")
        if accepted:
            latest = accepted[-1]
            row["实耗批次"] = f"{latest.get('material', '')}/{latest.get('batch', '')}"

    # ----- 回执查询 -----------------------------------------------------
    def list_receipts(
        self,
        *,
        treatment_id: int | None = None,
        material_id: int | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(store.receipts())
        if treatment_id is not None:
            rows = [row for row in rows if int(row.get("treatment_id", 0)) == treatment_id]
        if material_id is not None:
            rows = [row for row in rows if int(row.get("material_id", 0)) == material_id]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        return [dict(row) for row in rows]

    def get_receipt(self, receipt_id: str) -> dict[str, Any] | None:
        receipt = store.find_receipt(receipt_id)
        return dict(receipt) if receipt else None

    def receipts_for_treatment(self, treatment_id: int) -> dict[str, Any]:
        """实施页验收详情：按回执汇总已验收用量，供修复人员恢复未办完的处理。"""
        entry = store.find(self.MODULE, treatment_id)
        if entry is None:
            return {"ok": False, "message": f"{self.ENTITY} {treatment_id} 不存在或已归档"}
        receipts = [dict(row) for row in store.receipts_for_treatment(treatment_id)]
        accepted = [row for row in receipts if row.get("status") == RECEIPT_ACTIVE]
        pending = [row for row in receipts if row.get("status") == RECEIPT_PENDING]
        return {
            "ok": True,
            "treatment_id": treatment_id,
            "status": entry.get("status"),
            "material": entry.get("使用材料", ""),
            "accepted_quantity": sum(int(row.get("quantity", 0)) for row in accepted),
            "pending_quantity": sum(int(row.get("quantity", 0)) for row in pending),
            "receipts": receipts,
            "outstanding_receipt_id": pending[0]["receipt_id"] if pending else None,
        }

    # ----- 验收 ---------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        receipt_id: str | None = None,
        consumed_quantity: Any = None,
        material_id: int | None = None,
        idempotency_key: str | None = None,
    ) -> tuple:
        if action in ACCEPT_ACTIONS:
            return self._accept(
                entry_id,
                action,
                receipt_id=receipt_id,
                consumed_quantity=consumed_quantity,
                material_id=material_id,
                idempotency_key=idempotency_key,
            )
        if action == "撤销实耗":
            return self._revoke_by_treatment(entry_id, idempotency_key=idempotency_key)

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _accept(
        self,
        treatment_id: int,
        action: str,
        *,
        receipt_id: str | None,
        consumed_quantity: Any,
        material_id: int | None,
        idempotency_key: str | None,
    ) -> tuple:
        with store.lock:
            entry = store.find(self.MODULE, treatment_id)
            if entry is None:
                return None, f"{self.ENTITY} {treatment_id} 不存在或已归档"

            # 1. 同一个幂等键只扣一次；重复提交返回第一次的回执。
            #    已撤销的回执不再拦截，允许按新一次验收重新占量。
            if idempotency_key:
                existing = store.receipt_by_key(idempotency_key)
                if existing is not None and existing.get("status") != RECEIPT_REVOKED:
                    if int(existing.get("treatment_id", 0)) != treatment_id:
                        return None, f"幂等键 {idempotency_key} 已被其他验收的回执 {existing['receipt_id']} 占用"
                    return self._resume(
                        entry, action, existing,
                        quantity=_to_quantity(consumed_quantity),
                        idempotency_key=idempotency_key,
                    )

            quantity = _to_quantity(consumed_quantity)

            # 2. 这单已办结且已有生效回执：同一笔验收的重复提交不再扣第二次，
            #    直接返回那笔回执（即使调用方换了新的幂等键）。返工把单子重新
            #    打开后允许按新的实耗再记一笔回执。
            active = [row for row in store.receipts_for_treatment(treatment_id)
                      if row.get("status") == RECEIPT_ACTIVE]
            finalized = entry.get("status") == self.STATUS_ORDER[-1]
            if active and finalized:
                active_quantities = {int(row.get("quantity", 0)) for row in active}
                if quantity is not None and quantity not in active_quantities:
                    return None, (
                        f"{self.ENTITY}已验收，实耗回执 {active[-1]['receipt_id']} 记录 "
                        f"{int(active[-1].get('quantity', 0))} 份，与本次提交的 {quantity} 份不一致；"
                        "如需改用量请先办理返工并撤销原回执"
                    )
                return self._resume(
                    entry, action, active[-1],
                    idempotency_key=idempotency_key,
                    message=f"{self.ENTITY}已完成验收，沿用回执 {active[-1]['receipt_id']}，未重复扣减",
                )

            if quantity is None:
                return None, "验收需要填写实际用量（正整数）"

            material = self._resolve_material(entry, material_id)

            pending = self._pending_receipt(entry, material)

            # 3. 继续一笔待确认的回执：修复人员恢复未办完的处理。
            if receipt_id:
                receipt = store.find_receipt(receipt_id)
                if receipt is None:
                    return None, f"实耗核对回执 {receipt_id} 不存在"
                if int(receipt.get("treatment_id", 0)) != treatment_id:
                    return None, f"回执 {receipt['receipt_id']} 不属于实施记录 {treatment_id}"
                if receipt.get("status") == RECEIPT_REVOKED:
                    return None, f"回执 {receipt['receipt_id']} 已撤销，不能继续验收"
                if receipt.get("status") == RECEIPT_ACTIVE:
                    return self._resume(entry, action, receipt, idempotency_key=idempotency_key,
                                        message=f"回执 {receipt['receipt_id']} 已生效，未重复扣减")
                pending = receipt

            if material is None and pending is not None:
                material = store.find("material", int(pending.get("material_id", 0)))
            if material is None:
                return None, f"无法确定本次验收对应的材料批次：{entry.get('使用材料', '')}"

            if pending is not None:
                # 待确认回执已经占过量，这里只把预占确认成扣减，不再重复扣库存。
                reserved = int(pending.get("quantity", 0))
                if reserved != quantity:
                    return None, (
                        f"回执 {pending['receipt_id']} 已预占 {reserved} 份，与提交的 {quantity} 份不一致；"
                        "请按预占数量恢复验收，或先撤销原回执再按新用量提交"
                    )
                previous_status = entry.get("status", self.STATUS_ORDER[0])
                pending["status"] = RECEIPT_ACTIVE
                pending["quantity"] = quantity
                pending["confirmed_at"] = self._today()
                pending["last_error"] = None
                this_action = action
                if this_action not in (pending.get("action") or ""):
                    pending["action"] = this_action
                pending["held"] = False
                if idempotency_key:
                    store.index_receipt_key(idempotency_key, pending["receipt_id"])
                entry["status"] = self.ACTION_RULES[action]
                entry["pending"] = entry["status"] != self.STATUS_ORDER[-1]
                entry["abnormal"] = False
                entry["上次状态"] = previous_status
                self._sync_entry_material(entry, pending, material)
                result, result_message = self._receipt_result(
                    entry, pending, reused=False,
                    message=(
                        f"{self.ENTITY}已{action}，预占的实耗 {quantity} 份已确认，批次 "
                        f"{material.get('批次号', material['id'])} 余量 {int(material.get('现存数量', 0))} 份，"
                        f"回执 {pending['receipt_id']}"
                    ),
                )
                result["_receipt"]["idempotency_key"] = (
                    idempotency_key or result["_receipt"].get("idempotency_key"))
                return result, result_message

            available = MaterialService().available_quantity(int(material["id"]))
            if available < quantity:
                return None, (
                    f"材料储量不足无法验收：{material.get('材料名称', '')} "
                    f"批次 {material.get('批次号', '')} 可领用 {available} 份，本次需要 {quantity} 份"
                )

            previous_status = entry.get("status", self.STATUS_ORDER[0])

            # 4. 扣量。库存在锁内再校验一次，余量不足绝不落扣减。
            consumed = MaterialService().consume_for_treatment(
                int(material["id"]), quantity,
                treatment_id=treatment_id,
                receipt_no=None,
            )
            if not consumed["ok"]:
                return None, f"可用量冲突：{consumed['message']}"

            receipt = self._new_receipt(
                entry, material, quantity, action,
                status=RECEIPT_ACTIVE, idempotency_key=idempotency_key,
            )
            store.receipts().append(receipt)

            if idempotency_key:
                store.index_receipt_key(idempotency_key, receipt["receipt_id"])

            entry["status"] = self.ACTION_RULES[action]
            entry["pending"] = entry["status"] != self.STATUS_ORDER[-1]
            entry["abnormal"] = False
            entry["上次状态"] = previous_status
            self._sync_entry_material(entry, receipt, material)

            result, result_message = self._receipt_result(
                entry, receipt, reused=False,
                message=(
                    f"{self.ENTITY}已{action}，实耗 {quantity} 份已从批次 "
                    f"{material.get('批次号', material['id'])} 扣减，回执 {receipt['receipt_id']}"
                ),
            )
            return result, result_message

    def _resume(
        self,
        entry: dict[str, Any],
        action: str,
        receipt: dict[str, Any],
        *,
        quantity: int | None = None,
        idempotency_key: str | None = None,
        message: str | None = None,
    ) -> tuple:
        """重复提交/续办：不重复扣量，把验收状态推进到位并返回第一次的回执。"""
        if idempotency_key:
            store.index_receipt_key(idempotency_key, receipt["receipt_id"])
        material = store.find("material", int(receipt.get("material_id", 0)))
        if receipt.get("status") == RECEIPT_PENDING:
            held = int(receipt.get("quantity", 0))
            if quantity is not None and quantity != held:
                return None, (
                    f"回执 {receipt['receipt_id']} 已预占 {held} 份，与本次提交的 {quantity} 份不一致；"
                    "请按预占数量恢复验收，或先撤销原回执再按新用量提交"
                )
            # 预占阶段已经扣过库存，这里只把预占确认成生效回执，不再二次扣减。
            receipt["status"] = RECEIPT_ACTIVE
            receipt["held"] = False
            receipt["confirmed_at"] = self._today()
            receipt["last_error"] = None
            entry["status"] = self.ACTION_RULES[action]
            entry["pending"] = entry["status"] != self.STATUS_ORDER[-1]
            entry["abnormal"] = False
            entry["上次状态"] = entry.get("上次状态", entry.get("status"))
            if material is not None:
                self._sync_entry_material(entry, receipt, material)
            return self._receipt_result(
                entry, receipt, reused=False,
                message=message or (
                    f"{self.ENTITY}已{action}，预占的实耗 {held} 份已确认，回执 {receipt['receipt_id']}"
                ),
            )
        if receipt.get("status") == RECEIPT_ACTIVE:
            entry["status"] = self.ACTION_RULES[action]
            entry["pending"] = entry["status"] != self.STATUS_ORDER[-1]
            entry["abnormal"] = False
            if material is not None:
                self._sync_entry_material(entry, receipt, material)
        else:
            entry["待办回执"] = receipt["receipt_id"]
        return self._receipt_result(
            entry, receipt, reused=True,
            message=message or f"重复提交已合并，沿用首次回执 {receipt['receipt_id']}",
        )
    def begin_acceptance(
        self,
        treatment_id: int,
        *,
        consumed_quantity: Any,
        material_id: int | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """验收保存中断后的恢复入口：先占量，返回可续办的回执。

        不推进验收状态，只保证“确实配给这次验收的批次”被预占，余量不为负。
        """
        with store.lock:
            entry = store.find(self.MODULE, treatment_id)
            if entry is None:
                return {"ok": False, "message": f"{self.ENTITY} {treatment_id} 不存在或已归档"}
            if idempotency_key:
                existing = store.receipt_by_key(idempotency_key)
                if existing is not None and existing.get("status") != RECEIPT_REVOKED:
                    return {"ok": True, "reused": True, "receipt": dict(existing)}
            quantity = _to_quantity(consumed_quantity)
            if quantity is None:
                return {"ok": False, "message": "验收需要填写实际用量（正整数）"}
            material = self._resolve_material(entry, material_id)
            if material is None:
                return {"ok": False, "message": f"无法确定本次验收对应的材料批次：{entry.get('使用材料', '')}"}

            pending = self._pending_receipt(entry, material)
            if pending is not None:
                # 已经预占过，原样返回，重复提交不会二次占量。
                return {"ok": True, "reused": True, "receipt": dict(pending)}

            active = [row for row in store.receipts_for_treatment(treatment_id)
                      if row.get("status") == RECEIPT_ACTIVE]
            if active:
                # 这单已经验收过，不再重新预占；返回第一次的回执。
                return {"ok": True, "reused": True, "receipt": dict(active[-1]),
                        "message": f"{self.ENTITY}已完成验收，沿用回执 {active[-1]['receipt_id']}"}

            # 记录预占前的验收状态，撤销时据此恢复，不让单子卡在半截。
            entry["上次状态"] = entry.get("status", self.STATUS_ORDER[0])

            consumed = MaterialService().consume_for_treatment(
                int(material["id"]), quantity,
                treatment_id=treatment_id, receipt_no=None,
            )
            if not consumed["ok"]:
                return {"ok": False, "message": f"可用量冲突：{consumed['message']}"}

            receipt = self._new_receipt(
                entry, material, quantity, "验收记录",
                status=RECEIPT_PENDING, idempotency_key=idempotency_key,
                held=True,
            )
            store.receipts().append(receipt)
            if idempotency_key:
                store.index_receipt_key(idempotency_key, receipt["receipt_id"])
            return {"ok": True, "reused": False, "receipt": dict(receipt)}

    def revoke_receipt(
        self,
        receipt_id: str,
        *,
        idempotency_key: str | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """撤销回执：把尚未发生的扣量还回去，库房据此办理下一笔。"""
        with store.lock:
            receipt = store.find_receipt(receipt_id)
            if receipt is None:
                return {"ok": False, "message": f"实耗核对回执 {receipt_id} 不存在"}
            if idempotency_key and receipt.get("revoke_key") == idempotency_key:
                return {"ok": True, "reused": True, "receipt": dict(receipt)}
            if receipt.get("status") == RECEIPT_REVOKED:
                return {"ok": True, "reused": True, "receipt": dict(receipt)}

            entry = store.find(self.MODULE, int(receipt.get("treatment_id", 0)))
            material = store.find("material", int(receipt.get("material_id", 0)))
            if material is None:
                return {"ok": False, "message": "回执对应的材料批次不存在，无法释放"}
            if receipt.get("status") == RECEIPT_ACTIVE and entry is not None \
                    and entry.get("status") == self.STATUS_ORDER[-1]:
                # 已验收是办结状态；先办理返工把单子重新打开，才能回收这部分扣量。
                return {"ok": False, "message": "验收已办结，不能直接撤销实耗；请先办理返工再撤销"}

            released = MaterialService().release_quantity(int(material["id"]), int(receipt.get("quantity", 0)))
            if not released["ok"]:
                return released

            receipt["status"] = RECEIPT_REVOKED
            receipt["revoked_at"] = self._today()
            receipt["revoke_reason"] = reason or "验收未办结，释放预占"
            receipt["revoke_key"] = idempotency_key
            if receipt.get("held") is None:
                receipt["held"] = False
            if entry is not None:
                previous_status = entry.get("上次状态")
                if receipt.get("held"):
                    entry["status"] = previous_status or entry.get("status")
                entry["实施状态"] = entry.get("status")
                entry["待办回执"] = ""
                entry["回执编号"] = ""
                entry["已验收用量"] = sum(
                    int(row.get("quantity", 0))
                    for row in store.receipts_for_treatment(int(entry["id"]))
                    if row.get("status") == RECEIPT_ACTIVE
                )
                entry["材料余量"] = int(material.get("现存数量", 0))
            return {"ok": True, "reused": False, "receipt": dict(receipt)}

    def revoke_treatment(
        self,
        treatment_id: int,
        *,
        idempotency_key: str | None = None,
        reason: str = "",
        allow_active: bool = False,
    ) -> dict[str, Any]:
        """按实施记录撤销实耗：验收失败且不能继续办结时释放未发生的扣量。

        默认只撤销尚未确认的预占；已生效回执必须先返工解除办结才能回收。
        """
        with store.lock:
            allowed = (RECEIPT_PENDING, RECEIPT_ACTIVE) if allow_active else (RECEIPT_PENDING,)
            candidates = [
                row for row in store.receipts_for_treatment(treatment_id)
                if row.get("status") in allowed
            ]
            if not candidates:
                return {"ok": True, "reused": True, "receipts": []}
            results = []
            for receipt in candidates:
                result = self.revoke_receipt(
                    receipt["receipt_id"], idempotency_key=idempotency_key, reason=reason)
                if not result["ok"]:
                    return result
                results.append(result["receipt"])
            return {"ok": True, "reused": False, "receipts": results}

    # ----- 内部工具 -----------------------------------------------------
    def _revoke_by_treatment(self, treatment_id: int, *, idempotency_key: str | None) -> tuple:
        entry = store.find(self.MODULE, treatment_id)
        if entry is None:
            return None, f"{self.ENTITY} {treatment_id} 不存在或已归档"
        result = self.revoke_treatment(treatment_id, idempotency_key=idempotency_key)
        if not result["ok"]:
            return None, result["message"]
        return entry, "已撤销本次验收的实耗并释放未发生的扣量"

    def _pending_receipt(self, entry: dict[str, Any], material: dict[str, Any] | None) -> dict[str, Any] | None:
        for receipt in store.receipts_for_treatment(int(entry["id"])):
            if receipt.get("status") != RECEIPT_PENDING:
                continue
            if material is None or int(receipt.get("material_id", 0)) == int(material["id"]):
                return receipt
        return None

    def _resolve_material(self, entry: dict[str, Any], material_id: int | None) -> dict[str, Any] | None:
        """只能扣配给这次验收的批次：优先显式批次，其次按使用材料+入库状态匹配。"""
        if material_id is not None:
            material = store.find("material", material_id)
            if material is None or material.get("status") != "已入库":
                return None
            if not self._material_matches(entry, material):
                return None
            return material
        usage = str(entry.get("使用材料", "")).strip()
        if not usage:
            return None
        candidates = [m for m in store.rows("material") if self._material_matches(entry, m)]
        if not candidates:
            return None
        # 使用材料里点名了批次号的优先；其次按入库状态和 id 稳定排序。
        candidates.sort(key=lambda m: (
            not self._names_batch(usage, m),
            m.get("status") != "已入库",
            int(m.get("id", 0)),
        ))
        return candidates[0]

    @staticmethod
    def _names_batch(usage: str, material: dict[str, Any]) -> bool:
        batch = str(material.get("批次号", "")).strip()
        name = str(material.get("材料名称", "")).strip()
        return bool(batch and (usage == batch or batch in usage)) or usage == name

    def _material_matches(self, entry: dict[str, Any], material: dict[str, Any]) -> bool:
        usage = str(entry.get("使用材料", "")).strip()
        if not usage:
            return False
        name = str(material.get("材料名称", "")).strip()
        batch = str(material.get("批次号", "")).strip()
        if not name:
            return False
        if usage in (name, batch) or name in usage or (batch and batch in usage):
            return True
        # 实施记录若单列了批次字段（如“材料批次”“领用批次”），也按批次对上即可。
        for field, value in entry.items():
            if "批次" in str(field) and batch and str(value).strip() == batch:
                return True
        return False

    def _new_receipt(
        self,
        entry: dict[str, Any],
        material: dict[str, Any],
        quantity: int,
        action: str,
        *,
        status: str,
        idempotency_key: str | None,
        held: bool = False,
    ) -> dict[str, Any]:
        return {
            "receipt_id": store.next_receipt_id(),
            "id": store._receipt_seq,
            "type": "实耗核对回执",
            "treatment_id": int(entry["id"]),
            "修复部位": entry.get("修复部位", ""),
            "action": action,
            "material_id": int(material["id"]),
            "material": material.get("材料名称", ""),
            "batch": material.get("批次号", ""),
            "quantity": quantity,
            "status": status,
            "held": held,
            "idempotency_key": idempotency_key,
            "remaining_after": int(material.get("现存数量", 0)),
            "created_at": self._today(),
            "confirmed_at": self._today() if status == RECEIPT_ACTIVE else None,
        }

    def _receipt_result(
        self,
        entry: dict[str, Any],
        receipt: dict[str, Any],
        *,
        reused: bool,
        message: str,
    ) -> tuple:
        material = store.find("material", int(receipt.get("material_id", 0)))
        entry["回执编号"] = receipt["receipt_id"] if receipt.get("status") == RECEIPT_ACTIVE else entry.get("回执编号", "")
        entry["待办回执"] = receipt["receipt_id"] if receipt.get("status") == RECEIPT_PENDING else ""
        payload = dict(entry)
        payload["_receipt"] = {
            **dict(receipt),
            "material_remaining": int(material.get("现存数量", 0)) if material else 0,
            "reused": reused,
        }
        return payload, message

    def _sync_entry_material(self, entry: dict[str, Any], receipt: dict[str, Any], material: dict[str, Any]) -> None:
        entry["实耗批次"] = f"{material.get('材料名称', '')}/{material.get('批次号', '')}"
        entry["已验收用量"] = sum(
            int(row.get("quantity", 0))
            for row in store.receipts_for_treatment(int(entry["id"]))
            if row.get("status") == RECEIPT_ACTIVE
        )
        entry["待办回执"] = ""
        entry["材料余量"] = int(material.get("现存数量", 0))
        # 实施记录自带的“实施状态”列与验收状态保持同步，刷新后一眼能对上。
        entry["实施状态"] = entry.get("status", entry.get("实施状态", ""))

    @staticmethod
    def _today() -> str:
        from datetime import date
        return date.today().isoformat()

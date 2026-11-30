"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。

除了 ``SEED_ROWS`` 里的业务表，仓库还维护两类跨模块账本：

* ``receipts``：实耗核对回执。验收时按批次预占/扣减材料，回执是材料页和
  实施页共同读取的扣减依据；
* ``requisitions``：材料领用分配记录。库房据此判断下一笔领料能不能落批。

两类账本与业务表共用一把可重入锁，保证“检查可用量 + 扣减 + 写回执”是一个
原子动作，进程内并发不会把余量扣成负数。
"""
from __future__ import annotations

import threading
from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        """回到示例数据初始状态（测试和本地反复演练用）。"""
        with self.lock:
            self._tables: dict[str, list[dict[str, Any]]] = {
                name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
            }
            self._receipts: list[dict[str, Any]] = []
            self._requisitions: list[dict[str, Any]] = []
            self._receipt_seq = 0
            self._requisition_seq = 0
            # 幂等键 -> 回执/领用编号，重复提交时直接返回第一次的结果。
            self._receipt_key_index: dict[str, str] = {}
            self._requisition_key_index: dict[str, str] = {}

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    # ----- 实耗核对回执 -------------------------------------------------
    def receipts(self) -> list[dict[str, Any]]:
        return self._receipts

    def next_receipt_id(self) -> str:
        self._receipt_seq += 1
        return f"RCV-{self._receipt_seq:04d}"

    def find_receipt(self, receipt_id: str | int) -> dict[str, Any] | None:
        target = str(receipt_id).strip()
        for receipt in self._receipts:
            if str(receipt.get("receipt_id")) == target or str(receipt.get("id")) == target:
                return receipt
        return None

    def receipt_by_key(self, key: str) -> dict[str, Any] | None:
        receipt_id = self._receipt_key_index.get(key)
        return self.find_receipt(receipt_id) if receipt_id else None

    def index_receipt_key(self, key: str, receipt_id: str) -> None:
        if key:
            self._receipt_key_index[key] = receipt_id

    def receipts_for_treatment(self, treatment_id: int) -> list[dict[str, Any]]:
        return [
            receipt for receipt in self._receipts
            if int(receipt.get("treatment_id", 0)) == treatment_id
        ]

    def receipts_for_material(self, material_id: int) -> list[dict[str, Any]]:
        return [
            receipt for receipt in self._receipts
            if int(receipt.get("material_id", 0)) == material_id
        ]

    # ----- 材料领用分配 -------------------------------------------------
    def requisitions(self) -> list[dict[str, Any]]:
        return self._requisitions

    def next_requisition_id(self) -> str:
        self._requisition_seq += 1
        return f"REQ-{self._requisition_seq:04d}"

    def find_requisition(self, requisition_id: str | int) -> dict[str, Any] | None:
        target = str(requisition_id).strip()
        for item in self._requisitions:
            if str(item.get("requisition_id")) == target or str(item.get("id")) == target:
                return item
        return None

    def requisition_by_key(self, key: str) -> dict[str, Any] | None:
        requisition_id = self._requisition_key_index.get(key)
        return self.find_requisition(requisition_id) if requisition_id else None

    def index_requisition_key(self, key: str, requisition_id: str) -> None:
        if key:
            self._requisition_key_index[key] = requisition_id

    def requisitions_for_material(self, material_id: int) -> list[dict[str, Any]]:
        return [
            item for item in self._requisitions
            if int(item.get("material_id", 0)) == material_id
        ]

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()

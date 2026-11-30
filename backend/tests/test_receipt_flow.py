"""实耗核对回执的核心回归用例。

不依赖 pytest/httpx，直接在进程内调用领域服务；用 ``python -m unittest`` 运行：

    cd backend && .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import threading
import unittest

from app.services import service_for
from app.store import store

ISOLATION_MATERIAL_ID = 101
TREATMENT_ID = 201


class ReceiptFlowTest(unittest.TestCase):
    def setUp(self) -> None:
        store.reset()
        self.treatment = service_for("treatment")
        self.material = service_for("material")

    def availability(self) -> dict:
        return self.material.availability(ISOLATION_MATERIAL_ID)

    def test_acceptance_deducts_only_assigned_batch(self) -> None:
        entry, message = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=4, idempotency_key="k1")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["已验收用量"], 4)
        state = self.availability()
        self.assertEqual(state["on_hand"], 2)
        self.assertEqual(state["accepted_quantity"], 4)
        self.assertEqual(state["accepted_receipts"], ["RCV-0001"])

    def test_rejects_unmatched_batch_and_negative_stock(self) -> None:
        store.rows("material").append({
            "id": 301, "status": "已入库", "pending": False, "abnormal": False,
            "材料名称": "不相干材料", "规格型号": "-", "供应商": "-", "批次号": "B-X",
            "入库日期": "2026-11-01", "现存数量": 99, "材料状态": "已入库", "备注说明": "",
        })
        entry, message = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=1, material_id=301)
        self.assertIsNone(entry)
        self.assertIn("无法确定本次验收对应的材料批次", message)

        entry, message = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=7)
        self.assertIsNone(entry)
        self.assertIn("可领用 6 份", message)
        self.assertEqual(self.availability()["on_hand"], 6)

    def test_duplicate_submit_deducts_once_and_returns_first_receipt(self) -> None:
        first, _ = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=4, idempotency_key="same")
        second, message = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=4, idempotency_key="same")
        self.assertEqual(first["_receipt"]["receipt_id"], second["_receipt"]["receipt_id"])
        self.assertTrue(second["_receipt"]["reused"])
        self.assertIn("沿用首次回执", message)
        self.assertEqual(self.availability()["on_hand"], 2)
        self.assertEqual(len(self.treatment.list_receipts(treatment_id=TREATMENT_ID)), 1)

    def test_interrupted_save_resumes_from_pending_receipt(self) -> None:
        prehold = self.treatment.begin_acceptance(
            TREATMENT_ID, consumed_quantity=4, idempotency_key="resume")
        receipt_id = prehold["receipt"]["receipt_id"]
        self.assertEqual(prehold["receipt"]["status"], "待确认")
        self.assertEqual(self.availability()["available_quantity"], 2)

        detail = self.treatment.receipts_for_treatment(TREATMENT_ID)
        self.assertEqual(detail["outstanding_receipt_id"], receipt_id)
        self.assertEqual(detail["pending_quantity"], 4)

        entry, message = self.treatment.run_action(
            TREATMENT_ID, "验收记录", consumed_quantity=4, receipt_id=receipt_id)
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["_receipt"]["receipt_id"], receipt_id)
        self.assertEqual(entry["status"], "已验收")
        state = self.availability()
        self.assertEqual(state["on_hand"], 2)
        self.assertEqual(state["accepted_quantity"], 4)
        self.assertEqual(state["pending_quantity"], 0)

    def test_aborted_acceptance_releases_and_unblocks_next_requisition(self) -> None:
        self.treatment.begin_acceptance(TREATMENT_ID, consumed_quantity=4)
        blocked = self.material.allocate_requisition(
            ISOLATION_MATERIAL_ID, 3, requester="另一间修复室")
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["available_quantity"], 2)
        self.assertEqual(blocked["pending_receipts"], ["RCV-0001"])

        released = self.treatment.revoke_treatment(TREATMENT_ID, reason="验收失败")
        self.assertTrue(released["ok"])
        self.assertEqual(self.availability()["on_hand"], 6)
        self.assertEqual(self.treatment.get_entry(TREATMENT_ID)["status"], "待验收")

        granted = self.material.allocate_requisition(
            ISOLATION_MATERIAL_ID, 3, requester="另一间修复室")
        self.assertTrue(granted["ok"], granted)
        self.assertEqual(granted["requisition"]["receipt_basis"], [])
        self.assertEqual(self.availability()["available_quantity"], 3)

    def test_requisition_uses_receipt_basis_after_acceptance(self) -> None:
        self.treatment.run_action(TREATMENT_ID, "验收记录", consumed_quantity=4)
        result = self.material.allocate_requisition(ISOLATION_MATERIAL_ID, 3)
        self.assertFalse(result["ok"])
        self.assertEqual(result["accepted_quantity"], 4)
        self.assertEqual(result["accepted_receipts"], ["RCV-0001"])
        self.assertIn("已按实耗回执扣减 4 份", result["message"])
        ok = self.material.allocate_requisition(ISOLATION_MATERIAL_ID, 2)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(self.availability()["on_hand"], 0)

    def test_concurrent_acceptance_never_goes_negative(self) -> None:
        for offset in range(4):
            store.rows("treatment").append({
                "id": 500 + offset, "status": "待验收", "pending": True, "abnormal": False,
                "修复部位": f"并发{offset}", "处理工艺": "隔离加固", "使用材料": "隔离剂",
                "操作人员": "并发", "操作日期": "2026-11-30", "前后对比": "",
                "实施状态": "待验收", "备注说明": "",
            })
        outcomes: list[bool] = []
        guard = threading.Lock()

        def worker(treatment_id: int) -> None:
            entry, _ = self.treatment.run_action(
                treatment_id, "验收记录", consumed_quantity=2)
            with guard:
                outcomes.append(entry is not None)

        threads = [
            threading.Thread(target=worker, args=(500 + offset,))
            for offset in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sum(outcomes), 3)
        state = self.availability()
        self.assertEqual(state["on_hand"], 0)
        self.assertEqual(state["accepted_quantity"], 6)


if __name__ == "__main__":
    unittest.main()

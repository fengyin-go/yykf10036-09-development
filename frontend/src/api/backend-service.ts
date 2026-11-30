import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  MaterialAvailability,
  OverviewResult,
  PageResult,
  Receipt,
  Requisition,
  RequisitionResult,
  TreatmentReceipts,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export type ActionOptions = {
  consumedQuantity?: number | string
  materialId?: number
  receiptId?: string
  idempotencyKey?: string
  remark?: string
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  options: ActionOptions = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({
      action,
      consumed_quantity: options.consumedQuantity,
      material_id: options.materialId,
      receipt_id: options.receiptId,
      idempotency_key: options.idempotencyKey,
      remark: options.remark,
    }),
  })
  return await response.json()
}

export async function loadTreatmentReceipts(treatmentId: number): Promise<TreatmentReceipts> {
  const response = await request(`/api/treatment/${treatmentId}/receipts`)
  if (!response.ok) throw new Error('验收回执读取失败')
  return await response.json()
}

export async function loadReceipt(receiptId: string): Promise<Receipt> {
  const response = await request(`/api/treatment/receipts/${receiptId}`)
  if (!response.ok) throw new Error(`回执 ${receiptId} 读取失败`)
  return await response.json()
}

export async function beginAcceptance(
  treatmentId: number,
  consumedQuantity: number | string,
  idempotencyKey: string,
): Promise<{ ok: boolean; reused?: boolean; receipt?: Receipt; message?: string }> {
  const response = await request(`/api/treatment/${treatmentId}/acceptance`, {
    method: 'POST',
    body: JSON.stringify({ consumed_quantity: consumedQuantity, idempotency_key: idempotencyKey }),
  })
  return await response.json()
}

export async function revokeTreatment(
  treatmentId: number,
  reason = '',
): Promise<{ ok: boolean; receipts?: Receipt[]; message?: string }> {
  const response = await request(`/api/treatment/${treatmentId}/revoke`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
  return await response.json()
}

export async function loadMaterialAvailability(materialId: number): Promise<MaterialAvailability> {
  const response = await request(`/api/material/${materialId}/availability`)
  if (!response.ok) throw new Error('材料可领用量读取失败')
  return await response.json()
}

export async function allocateMaterial(
  materialId: number,
  quantity: number,
  requester: string,
  idempotencyKey: string,
): Promise<RequisitionResult> {
  const response = await request(`/api/material/${materialId}/requisitions`, {
    method: 'POST',
    body: JSON.stringify({ quantity, requester, idempotency_key: idempotencyKey }),
  })
  const payload = (await response.json()) as RequisitionResult
  return payload
}

export async function loadRequisitions(materialId: number): Promise<Requisition[]> {
  const response = await request(`/api/material/${materialId}/requisitions`)
  if (!response.ok) throw new Error('领用记录读取失败')
  const payload = (await response.json()) as { items: Requisition[] }
  return payload.items
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

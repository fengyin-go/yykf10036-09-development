/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  receipt?: Receipt | null
}

export type Receipt = {
  receipt_id: string
  treatment_id: number
  material_id: number
  material: string
  batch: string
  quantity: number
  status: '已生效' | '待确认' | '已撤销'
  held?: boolean
  idempotency_key?: string | null
  remaining_after?: number
  material_remaining?: number
  last_error?: string | null
  created_at?: string
  confirmed_at?: string | null
  revoked_at?: string
  revoke_reason?: string
}

export type TreatmentReceipts = {
  ok: boolean
  treatment_id: number
  status: string
  material: string
  accepted_quantity: number
  pending_quantity: number
  receipts: Receipt[]
  outstanding_receipt_id: string | null
}

export type MaterialAvailability = {
  ok: boolean
  material_id: number
  material: string
  batch: string
  status: string
  on_hand: number
  available_quantity: number
  accepted_quantity: number
  pending_quantity: number
  accepted_receipts: string[]
  pending_receipts: string[]
  receipts: Receipt[]
  requisition_quantity: number
}

export type Requisition = {
  requisition_id: string
  material_id: number
  material: string
  batch: string
  quantity: number
  requester: string
  status: string
  receipt_basis: string[]
  remaining_after: number
}

export type RequisitionResult = {
  ok: boolean
  reused?: boolean
  message: string
  requisition?: Requisition
  available_quantity?: number
  accepted_quantity?: number
  pending_quantity?: number
  accepted_receipts?: string[]
  pending_receipts?: string[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

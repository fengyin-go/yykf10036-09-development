<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-if="isTreatment" data-testid="col-accepted">已验收用量</th>
          <th v-if="isTreatment" data-testid="col-batch">实耗批次</th>
          <th v-if="isTreatment" data-testid="col-receipt">实耗回执</th>
          <th v-if="isMaterial" data-testid="col-available">可领用量</th>
          <th v-if="isMaterial" data-testid="col-consumed">已验收扣减</th>
          <th v-if="isMaterial" data-testid="col-held">待确认预占</th>
          <th v-if="isMaterial" data-testid="col-receipt">实耗回执</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-if="isTreatment" data-testid="accepted-quantity">{{ row['已验收用量'] ?? 0 }}</td>
          <td v-if="isTreatment">{{ row['实耗批次'] || '—' }}</td>
          <td v-if="isTreatment">
            <span v-if="row['待办回执']" class="badge pending">待确认 {{ row['待办回执'] }}</span>
            <span v-else-if="row['回执编号']">{{ row['回执编号'] }}</span>
            <span v-else>—</span>
          </td>
          <td v-if="isMaterial" data-testid="available-quantity">{{ row['可领用量'] ?? row['现存数量'] ?? '—' }}</td>
          <td v-if="isMaterial">{{ row['已验收扣减'] ?? 0 }}</td>
          <td v-if="isMaterial">{{ row['待确认预占'] ?? 0 }}</td>
          <td v-if="isMaterial">{{ row['实耗回执'] || '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="isTreatment"
              class="link"
              type="button"
              :data-testid="`receipts-${row.id}`"
              @click="openTreatmentDetail(row)"
            >
              验收详情
            </button>
            <button
              v-if="isMaterial"
              class="link"
              type="button"
              :data-testid="`availability-${row.id}`"
              @click="openMaterialDetail(row)"
            >
              实耗核对
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="tableColspan" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <p v-if="notice" class="notice" :class="{ error: noticeError }" data-testid="notice">
      {{ notice }}
    </p>

    <!-- 实施页：验收详情，刷新后可直接核对已验收用量与回执 -->
    <section v-if="isTreatment && treatmentDetail" class="receipt-panel" data-testid="treatment-detail">
      <header class="panel-head">
        <h3>验收详情 · 实施记录 {{ treatmentDetail.treatment_id }}</h3>
        <span class="panel-meta">
          当前状态：{{ treatmentDetail.status }}，材料：{{ treatmentDetail.material }}
        </span>
      </header>
      <div class="receipt-summary">
        <span>已验收用量：<strong data-testid="detail-accepted">{{ treatmentDetail.accepted_quantity }}</strong> 份</span>
        <span>待确认预占：<strong>{{ treatmentDetail.pending_quantity }}</strong> 份</span>
        <span v-if="treatmentDetail.outstanding_receipt_id">
          待恢复回执：<strong data-testid="outstanding-receipt">{{ treatmentDetail.outstanding_receipt_id }}</strong>
        </span>
      </div>
      <table class="receipt-table">
        <thead>
          <tr><th>回执编号</th><th>材料批次</th><th>实耗数量</th><th>状态</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="receipt in treatmentDetail.receipts" :key="receipt.receipt_id" :data-testid="`receipt-${receipt.receipt_id}`">
            <td>{{ receipt.receipt_id }}</td>
            <td>{{ receipt.material }} / {{ receipt.batch }}</td>
            <td>{{ receipt.quantity }}</td>
            <td>{{ receipt.status }}</td>
            <td>{{ receipt.status === '已撤销' ? receipt.revoke_reason : (receipt.created_at || '') }}</td>
          </tr>
          <tr v-if="!treatmentDetail.receipts.length">
            <td colspan="5" class="empty-state">本次验收还没有实耗核对回执</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 材料页：尚可领用余量与扣减依据，并可直接办理下一笔领料 -->
    <section v-if="isMaterial && materialDetail" class="receipt-panel" data-testid="material-detail">
      <header class="panel-head">
        <h3>实耗核对 · {{ materialDetail.material }}（批次 {{ materialDetail.batch }}）</h3>
        <span class="panel-meta">材料状态：{{ materialDetail.status }}</span>
      </header>
      <div class="receipt-summary">
        <span>当前可领用：<strong data-testid="detail-available">{{ materialDetail.available_quantity }}</strong> 份</span>
        <span>已验收扣减：<strong data-testid="detail-consumed">{{ materialDetail.accepted_quantity }}</strong> 份</span>
        <span>待确认预占：<strong data-testid="detail-held">{{ materialDetail.pending_quantity }}</strong> 份</span>
        <span>本批已分配领用：<strong>{{ materialDetail.requisition_quantity }}</strong> 份</span>
      </div>
      <table class="receipt-table">
        <thead>
          <tr><th>回执编号</th><th>实施记录</th><th>实耗数量</th><th>状态</th><th>余量</th></tr>
        </thead>
        <tbody>
          <tr v-for="receipt in materialDetail.receipts" :key="receipt.receipt_id" :data-testid="`mat-receipt-${receipt.receipt_id}`">
            <td>{{ receipt.receipt_id }}</td>
            <td>{{ receipt.treatment_id }}</td>
            <td>{{ receipt.quantity }}</td>
            <td>{{ receipt.status }}</td>
            <td>{{ receipt.remaining_after }}</td>
          </tr>
          <tr v-if="!materialDetail.receipts.length">
            <td colspan="5" class="empty-state">暂无实耗扣减回执</td>
          </tr>
        </tbody>
      </table>

      <form class="allocate-form" @submit.prevent="submitRequisition">
        <label>
          <span>本次领用数量</span>
          <input v-model="requisition.quantity" :data-testid="'requisition-quantity'" type="number" min="1" required />
        </label>
        <label>
          <span>申请单位</span>
          <input v-model="requisition.requester" data-testid="requisition-requester" placeholder="如：另一间修复室" />
        </label>
        <button class="btn primary" type="submit" data-testid="requisition-submit" :disabled="requisition.busy">
          {{ requisition.busy ? '办理中…' : '办理领用分配' }}
        </button>
      </form>
      <p v-if="requisition.message" class="notice" :class="{ error: !requisition.ok }" data-testid="requisition-result">
        {{ requisition.message }}
      </p>
      <p v-if="requisition.items.length" class="panel-meta" data-testid="requisition-history">
        已分配：{{ requisition.items.map((item) => `${item.requisition_id} ${item.quantity}份`).join('，') }}
      </p>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 验收弹窗：确认实际用量；中断后按回执恢复或撤销 -->
    <div v-if="acceptance.open" class="modal-backdrop" data-testid="acceptance-modal">
      <form class="modal" @submit.prevent="submitAcceptance">
        <h3>{{ acceptance.receiptId ? '恢复验收' : '验收记录' }} · 实施记录 {{ acceptance.row?.id }}</h3>
        <p class="modal-hint">
          使用材料：{{ acceptance.row?.['使用材料'] ?? '—' }}。
          只有确实配给这次验收的批次才会扣减，余量不会扣成负数。
        </p>
        <p v-if="acceptance.receiptId" class="modal-hint">
          发现未返回的回执 <strong data-testid="acceptance-receipt">{{ acceptance.receiptId }}</strong>，
          已预占的用量会按原回执确认，不会重复扣减。
        </p>
        <label class="create-field">
          <span>实际用量（份）</span>
          <input
            v-model="acceptance.quantity"
            data-testid="acceptance-quantity"
            type="number"
            min="1"
            required
            :readonly="Boolean(acceptance.receiptId)"
          />
        </label>
        <p v-if="acceptance.error" class="notice error" data-testid="acceptance-error">{{ acceptance.error }}</p>
        <p v-if="acceptance.message" class="notice" data-testid="acceptance-message">{{ acceptance.message }}</p>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="acceptance-cancel" @click="closeAcceptance">关闭</button>
          <button
            v-if="acceptance.receiptId"
            class="btn"
            type="button"
            data-testid="acceptance-revoke"
            :disabled="acceptance.busy"
            @click="revokeAcceptance"
          >
            撤销实耗并释放
          </button>
          <button class="btn primary" type="submit" data-testid="acceptance-submit" :disabled="acceptance.busy">
            {{ acceptance.busy ? '提交中…' : acceptance.receiptId ? '恢复并完成验收' : '确认验收' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  allocateMaterial,
  beginAcceptance,
  createEntry,
  downloadEntries,
  listEntries,
  loadMaterialAvailability,
  loadRequisitions,
  loadTreatmentReceipts,
  moduleMeta,
  revokeTreatment,
  runAction as applyAction,
} from '@/api/backend-service'
import type {
  EntryRow,
  MaterialAvailability,
  Receipt,
  Requisition,
  TreatmentReceipts,
} from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isTreatment = meta.key === 'treatment'
const isMaterial = meta.key === 'material'

const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const notice = ref('')
const noticeError = ref(false)

const tableColspan = computed(() => {
  const extra = isTreatment ? 3 : isMaterial ? 4 : 0
  return meta.fields.length + extra + 2
})

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

// ----- 实施页：验收与回执 ------------------------------------------------
const acceptance = reactive({
  open: false,
  action: '验收记录',
  row: null as EntryRow | null,
  quantity: '',
  receiptId: '',
  idempotencyKey: '',
  busy: false,
  error: '',
  message: '',
})
const treatmentDetail = ref<TreatmentReceipts | null>(null)

// ----- 材料页：可领用量与领用分配 ---------------------------------------
const materialDetail = ref<MaterialAvailability | null>(null)
const requisition = reactive({
  quantity: '',
  requester: '',
  idempotencyKey: '',
  busy: false,
  message: '',
  ok: true,
  items: [] as Requisition[],
})

function resetNotice() {
  notice.value = ''
  noticeError.value = false
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  resetNotice()
  if (isTreatment && (action === '验收记录' || action === '确认完成')) {
    await openAcceptance(action, row)
    return
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function newKey(prefix: string, rowId: number) {
  return `${prefix}-${rowId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

async function openAcceptance(action: string, row: EntryRow) {
  acceptance.open = true
  acceptance.action = action
  acceptance.row = row
  acceptance.error = ''
  acceptance.message = ''
  acceptance.receiptId = ''
  acceptance.quantity = ''
  // 同一次验收的重试沿用同一个幂等键，重复提交只扣一次。
  acceptance.idempotencyKey = newKey('accept', Number(row.id))
  try {
    const detail = await loadTreatmentReceipts(Number(row.id))
    treatmentDetail.value = detail
    if (detail.outstanding_receipt_id) {
      acceptance.receiptId = detail.outstanding_receipt_id
      acceptance.quantity = String(detail.pending_quantity || '')
    } else if (detail.accepted_quantity) {
      acceptance.quantity = String(detail.accepted_quantity)
    }
  } catch (error) {
    acceptance.error = error instanceof Error ? error.message : '验收详情读取失败'
  }
}

function closeAcceptance() {
  acceptance.open = false
  acceptance.busy = false
}

async function submitAcceptance() {
  if (!acceptance.row) return
  acceptance.busy = true
  acceptance.error = ''
  acceptance.message = ''
  const treatmentId = Number(acceptance.row.id)
  try {
    // 两段式保存：先按回执预占实耗，再推进验收。第二段中断时，预占回执
    // 会留在实施页和材料页，刷新后可按回执恢复或撤销释放。
    let receiptId = acceptance.receiptId
    if (!receiptId) {
      const prehold = await beginAcceptance(treatmentId, acceptance.quantity, acceptance.idempotencyKey)
      if (!prehold.ok) throw new Error(prehold.message ?? '验收保存失败')
      receiptId = prehold.receipt?.receipt_id ?? ''
      if (receiptId) acceptance.receiptId = receiptId
    }
    const result = await applyAction('treatment', treatmentId, acceptance.action, {
      consumedQuantity: acceptance.quantity,
      receiptId: receiptId || undefined,
      idempotencyKey: acceptance.idempotencyKey,
    })
    if (!result.ok) throw new Error(result.message)
    acceptance.message = result.message
    if (result.receipt?.receipt_id) {
      acceptance.receiptId = result.receipt.receipt_id
    }
    notice.value = result.message
    noticeError.value = false
    await reload()
    await refreshTreatmentDetail(treatmentId)
  } catch (error) {
    acceptance.error = error instanceof Error ? error.message : '验收失败'
    await refreshTreatmentDetail(treatmentId)
  } finally {
    acceptance.busy = false
  }
}

async function revokeAcceptance() {
  if (!acceptance.row) return
  acceptance.busy = true
  acceptance.error = ''
  try {
    const result = await revokeTreatment(
      Number(acceptance.row.id),
      acceptance.receiptId ? `验收失败，撤销回执 ${acceptance.receiptId}` : '验收失败，释放预占',
    )
    if (!result.ok) throw new Error(result.message ?? '撤销失败')
    acceptance.receiptId = ''
    acceptance.quantity = ''
    acceptance.message = '未发生的扣量已撤销并释放，库房可据此办理下一笔'
    notice.value = acceptance.message
    noticeError.value = false
    await reload()
    await refreshTreatmentDetail(Number(acceptance.row.id))
  } catch (error) {
    acceptance.error = error instanceof Error ? error.message : '撤销失败'
  } finally {
    acceptance.busy = false
  }
}

async function refreshTreatmentDetail(treatmentId: number) {
  try {
    treatmentDetail.value = await loadTreatmentReceipts(treatmentId)
  } catch {
    treatmentDetail.value = null
  }
}

async function openTreatmentDetail(row: EntryRow) {
  resetNotice()
  await refreshTreatmentDetail(Number(row.id))
}

// ----- 材料页 -----------------------------------------------------------
async function refreshMaterialDetail(materialId: number) {
  materialDetail.value = await loadMaterialAvailability(materialId)
  requisition.items = await loadRequisitions(materialId)
}

async function openMaterialDetail(row: EntryRow) {
  resetNotice()
  requisition.message = ''
  requisition.ok = true
  requisition.busy = false
  requisition.quantity = ''
  requisition.requester = ''
  requisition.idempotencyKey = newKey('req', Number(row.id))
  try {
    await refreshMaterialDetail(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '材料可领用量读取失败'
  }
}

async function submitRequisition() {
  if (!materialDetail.value) return
  requisition.busy = true
  requisition.message = ''
  try {
    const quantity = Number(requisition.quantity)
    const result = await allocateMaterial(
      materialDetail.value.material_id,
      quantity,
      requisition.requester,
      requisition.idempotencyKey,
    )
    requisition.ok = result.ok
    requisition.message = result.message
    noticeError.value = !result.ok
    notice.value = result.message
    if (result.ok) {
      // 分配成功后换一个幂等键，下一笔领用按新单办理。
      requisition.idempotencyKey = newKey('req', materialDetail.value.material_id)
      requisition.quantity = ''
    }
    await reload()
    await refreshMaterialDetail(materialDetail.value.material_id)
  } catch (error) {
    requisition.ok = false
    requisition.message = error instanceof Error ? error.message : '领用分配失败'
  } finally {
    requisition.busy = false
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

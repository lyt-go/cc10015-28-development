<template>
  <section class="receive-panel" data-testid="analysis-receive-panel">
    <h3>收样登记（关联送检交割件号）</h3>
    <p class="muted">
      录入送检交割箱单中的实际交割件号；同号件按实验室隔离，跨室签收会被拒绝。
      重复提交同一件号只生效一次，并返回原签收记录。
    </p>
    <form class="receive-form" @submit.prevent="submit">
      <label><span>分析申请单</span>
        <select v-model.number="requestId" data-testid="ar-req" required>
          <option v-for="row in requests" :key="row.id" :value="Number(row.id)">
            #{{ row.id }} {{ row.申请样品 }}（{{ row.status }}）
          </option>
        </select></label>
      <label><span>交割件号</span>
        <input v-model="pieceNo" data-testid="ar-piece" placeholder="如 W1" required /></label>
      <label><span>签收实验室</span>
        <select v-model="lab" data-testid="ar-lab" required>
          <option value="" disabled>请选择</option>
          <option value="甲室">甲室</option>
          <option value="乙室">乙室</option>
        </select></label>
      <label><span>接收人</span>
        <input v-model="receiver" data-testid="ar-person" required /></label>
      <div class="row-actions">
        <button class="btn primary" type="submit" data-testid="ar-submit">登记签收</button>
        <button class="btn" type="button" data-testid="ar-lookup" @click="lookup">查询原签收</button>
      </div>
    </form>
    <pre v-if="message" class="receive-result" data-testid="ar-result">{{ message }}</pre>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEntries, lookupPieceForAnalysis, receiveForAnalysis } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const requests = ref<EntryRow[]>([])
const requestId = ref<number | null>(null)
const pieceNo = ref('')
const lab = ref('')
const receiver = ref('')
const message = ref('')

async function loadRequests() {
  const page = await listEntries('analysis_request', {})
  requests.value = page.items
  if (!requestId.value && requests.value.length) requestId.value = Number(requests.value[0].id)
}

async function submit() {
  if (requestId.value === null) return
  const r = await receiveForAnalysis(requestId.value, {
    交割件号: pieceNo.value.trim(),
    签收实验室: lab.value,
    接收人: receiver.value,
  })
  message.value = r.message
  await loadRequests()
}

async function lookup() {
  if (requestId.value === null) return
  try {
    const d = await lookupPieceForAnalysis(requestId.value, pieceNo.value.trim(), lab.value)
    if (d.message) { message.value = d.message; return }
    message.value = JSON.stringify(
      {
        交割件号: d.交割件号,
        样品编号: d.样品编号,
        封包编号: d.封包编号,
        当前状态: d.当前状态,
        能否签收: d.能否签收,
        退运办理方: d.退运办理方,
        原签收记录: d.原签收记录,
      },
      null,
      2,
    )
  } catch (e) {
    message.value = e instanceof Error ? e.message : '查询失败'
  }
}

onMounted(loadRequests)
</script>

<style scoped>
.receive-panel { background: #fff; border: 1px solid var(--border-color, #e2e8f0); border-radius: 8px; padding: 16px; margin-top: 20px; }
.receive-panel h3 { margin-top: 0; }
.muted { color: var(--text-secondary, #4a5568); font-size: 13px; }
.receive-form { display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)) auto; gap: 12px; align-items: end; }
.receive-form label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--text-secondary, #4a5568); }
.receive-form input, .receive-form select { padding: 6px 8px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; }
.receive-result { background: #f7fafc; border-radius: 6px; padding: 10px; font-size: 12px; white-space: pre-wrap; }
@media (max-width: 960px) { .receive-form { grid-template-columns: 1fr 1fr; } }
</style>

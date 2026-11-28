<template>
  <section class="page delivery-page">
    <header class="page-head">
      <div>
        <h2>送检交割</h2>
        <p class="page-desc">
          整批样品封包交割：库管确认出箱后为每件实物打印交割件号，接收人凭件号登记签收；
          件号按实验室隔离，跨室同号件拒绝签收，撤出与退运在箱单上全程可追溯。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-seal" type="button" @click="openSeal">整批封包</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">封包总数</span>
        <strong class="stat-value">{{ packages.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可签收件</span>
        <strong class="stat-value">{{ receivableCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已签收件</span>
        <strong class="stat-value">{{ receivedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">撤出/退运件</span>
        <strong class="stat-value">{{ returnedCount }}</strong>
      </article>
    </div>

    <!-- 封包列表 -->
    <table class="data-table">
      <thead>
        <tr>
          <th>封包编号</th><th>目的实验室</th><th>库管员</th><th>封包日期</th>
          <th>出箱日期</th><th>箱单版本</th><th>当前状态</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="pkg in packages" :key="pkg.id" :data-testid="`pkg-row-${pkg.id}`"
            :data-status="pkg.status" :class="{ abnormal: pkg.abnormal }">
          <td>{{ pkg.封包编号 }}</td>
          <td>{{ pkg.目的实验室 }}</td>
          <td>{{ pkg.库管员 }}</td>
          <td>{{ pkg.封包日期 }}</td>
          <td>{{ pkg.出箱日期 ?? '—' }}</td>
          <td>v{{ pkg.箱单版本 }}（打印{{ pkg.打印次数 }}次）</td>
          <td>{{ pkg.status }}<span v-if="pkg.abnormal" class="tag-warn">含退运/撤出</span></td>
          <td class="row-actions">
            <button class="link" type="button" data-testid="view-manifest" @click="viewManifest(pkg)">查看箱单</button>
            <button v-if="pkg.status === '封包中'" class="link" type="button"
                    data-testid="confirm-dispatch" @click="onDispatch(pkg)">确认出箱</button>
            <button v-if="pkg.status === '已出箱'" class="link" type="button"
                    data-testid="archive-pkg" @click="onArchive(pkg)">归档箱单</button>
          </td>
        </tr>
        <tr v-if="!packages.length">
          <td colspan="8" class="empty-state">暂无送检交割封包，先把已入库样品整批封包</td>
        </tr>
      </tbody>
    </table>

    <div class="delivery-grid">
      <!-- 件号追踪 / 收样签收 -->
      <section class="panel">
        <h3>件号追踪与实验室签收</h3>
        <form class="inline-form" @submit.prevent="onTrack">
          <input v-model="trackNo" data-testid="track-input" placeholder="录入交割件号，如 W1" required />
          <button class="btn" type="submit" data-testid="track-btn">追踪件号</button>
        </form>
        <div v-if="trackResult" class="result-box" data-testid="track-result">
          <p v-if="trackResult.message" class="error-text">{{ trackResult.message }}</p>
          <template v-else>
            <p>件号 {{ trackResult.交割件号 }} 命中 {{ trackResult.命中条数 }} 件（同号件按实验室隔离）</p>
            <table class="sub-table">
              <thead><tr><th>实验室</th><th>封包</th><th>样品</th><th>状态</th><th>可签收</th><th>退运办理方</th></tr></thead>
              <tbody>
                <tr v-for="d in trackResult.明细" :key="d.id">
                  <td>{{ d.目的实验室 }}</td><td>{{ d.封包编号 }}</td><td>{{ d.样品编号 }}</td>
                  <td>{{ d.状态 }}</td>
                  <td>{{ d.可签收 ? '可签收' : '不可签收' }}</td>
                  <td>{{ d.退运方 ?? '—' }}</td>
                </tr>
              </tbody>
            </table>
          </template>
        </div>

        <h4>接收人凭件号登记签收</h4>
        <form class="stack-form" @submit.prevent="onReceive">
          <label><span>交割件号</span>
            <input v-model="receiveForm.交割件号" data-testid="receive-no" required /></label>
          <label><span>签收实验室</span>
            <select v-model="receiveForm.签收实验室" data-testid="receive-lab" required>
              <option value="" disabled>请选择</option>
              <option value="甲室">甲室</option>
              <option value="乙室">乙室</option>
            </select></label>
          <label><span>接收人</span>
            <input v-model="receiveForm.接收人" data-testid="receive-person" required /></label>
          <label><span>封包编号（同号件跨室时必填）</span>
            <input v-model="receiveForm.封包编号" data-testid="receive-pkg" placeholder="可选" /></label>
          <button class="btn primary" type="submit" data-testid="receive-submit">登记签收</button>
        </form>
        <p v-if="receiveMessage" class="result-text" data-testid="receive-message">{{ receiveMessage }}</p>
      </section>

      <!-- 箱单详情 -->
      <section class="panel" v-if="manifest">
        <h3>箱单 {{ manifest.封包编号 }}
          <span class="tag">{{ manifest.箱单状态 }} · v{{ manifest.箱单版本 }} · 已打印{{ manifest.累计打印次数 }}次</span>
        </h3>
        <p class="muted">目的实验室：{{ manifest.目的实验室 }} ｜ 库管员：{{ manifest.库管员 }}
          ｜ 出箱日期：{{ manifest.出箱日期 ?? '未出箱' }}</p>
        <table class="sub-table">
          <thead>
            <tr><th>样品编号</th><th>实物内容</th><th>交割件号</th><th>状态</th>
              <th>已交运</th><th>能否签收</th><th>退运办理方</th></tr>
          </thead>
          <tbody>
            <tr v-for="line in manifest.实物明细" :key="line.样品编号">
              <td>{{ line.样品编号 }}</td><td>{{ line.实物内容 }}</td>
              <td><strong>{{ line.交割件号 }}</strong></td><td>{{ line.当前状态 }}</td>
              <td>{{ line.是否已交运 }}</td><td>{{ line.能否签收 }}</td>
              <td>{{ line.退运办理方 }}</td>
            </tr>
          </tbody>
        </table>
        <div class="row-actions">
          <button class="btn" type="button" data-testid="print-manifest" @click="onPrint(manifest)">重新打印箱单</button>
          <button v-if="manifest.箱单状态 === '封包中'" class="btn" type="button"
                  data-testid="withdraw-btn" @click="openWithdraw(manifest)">封包中撤出</button>
          <button v-if="manifest.箱单状态 !== '封包中'" class="btn" type="button"
                  data-testid="return-btn" @click="openReturn(manifest)">登记退运</button>
        </div>
        <div v-if="progress" class="progress-box" data-testid="progress-box">
          <h4>库管核对：箱中接收进度</h4>
          <p>已出箱 {{ progress.已出箱件数 }} 件 ｜ 已签收 {{ progress.已签收件数 }} 件
            ｜ 待签收 {{ progress.待签收件数 }} 件 ｜ 已退运 {{ progress.已退运件数 }} 件
            ｜ 撤出 {{ progress.封包中撤出件数 }} 件</p>
          <p>未收到件号：{{ progress.未收到件号.length ? progress.未收到件号.join('、') : '无' }}</p>
        </div>
      </section>
    </div>

    <!-- 封包弹窗 -->
    <div v-if="showSeal" class="modal-backdrop" data-testid="seal-modal">
      <form class="modal" @submit.prevent="onCreatePackage">
        <h3>整批样品封包</h3>
        <label class="create-field"><span>目的实验室</span>
          <select v-model="sealForm.目的实验室" data-testid="seal-lab" required>
            <option value="" disabled>请选择</option>
            <option value="甲室">甲室</option>
            <option value="乙室">乙室</option>
          </select></label>
        <label class="create-field"><span>库管员</span>
          <input v-model="sealForm.库管员" data-testid="seal-keeper" required /></label>
        <label class="create-field"><span>样品编号（逗号分隔，须已入库）</span>
          <input v-model="sealForm.sampleText" data-testid="seal-samples"
                 placeholder="SAMP-A-01, SAMP-A-W3" required /></label>
        <label class="create-field"><span>备注说明</span>
          <input v-model="sealForm.备注说明" data-testid="seal-remark" /></label>
        <p v-if="sealMessage" class="error-text">{{ sealMessage }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSeal = false">取消</button>
          <button class="btn primary" type="submit" data-testid="seal-submit">确认封包</button>
        </div>
      </form>
    </div>

    <!-- 撤出/退运弹窗 -->
    <div v-if="changeModal.show" class="modal-backdrop" data-testid="change-modal">
      <form class="modal" @submit.prevent="onSubmitChange">
        <h3>{{ changeModal.mode === 'withdraw' ? '封包中撤出（不取得件号）' : '登记退运（原件号保留并失效）' }}</h3>
        <label class="create-field"><span>样品编号</span>
          <input v-model="changeModal.样品编号" data-testid="change-sample" required /></label>
        <label class="create-field"><span>退运办理方</span>
          <input v-model="changeModal.退运办理方" data-testid="change-party"
                 placeholder="如：委托方实验室 / 航次调查组" required /></label>
        <label class="create-field"><span>退运原因</span>
          <input v-model="changeModal.退运原因" data-testid="change-reason" /></label>
        <p v-if="changeModal.message" class="error-text">{{ changeModal.message }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="changeModal.show = false">取消</button>
          <button class="btn primary" type="submit" data-testid="change-submit">确认</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  archiveDeliveryPackage,
  confirmDispatch,
  createDeliveryPackage,
  deliveryPackageProgress,
  listDeliveryPackages,
  printDeliveryManifest,
  receiveDeliveryPiece,
  registerDeliveryReturn,
  trackDeliveryPiece,
  withdrawDeliveryItem,
  type DeliveryPackage,
} from '@/api/backend-service'

const packages = ref<DeliveryPackage[]>([])
const manifest = ref<Record<string, any> | null>(null)
const progress = ref<Record<string, any> | null>(null)
const trackNo = ref('')
const trackResult = ref<Record<string, any> | null>(null)
const receiveMessage = ref('')
const receiveForm = reactive({ 交割件号: '', 签收实验室: '', 接收人: '', 封包编号: '' })

const showSeal = ref(false)
const sealMessage = ref('')
const sealForm = reactive({ 目的实验室: '', 库管员: '', sampleText: '', 备注说明: '' })

const changeModal = reactive({
  show: false, mode: 'withdraw' as 'withdraw' | 'return',
  packageId: 0, 样品编号: '', 退运办理方: '', 退运原因: '', message: '',
})

const receivableCount = ref(0)
const receivedCount = ref(0)
const returnedCount = ref(0)

async function reload() {
  const page = await listDeliveryPackages({ size: '200' })
  packages.value = page.items as unknown as DeliveryPackage[]
  const snapshot = await fetch('/api/snapshot/sample_delivery_package').then((r) => r.json())
  const cross = snapshot.cross_reference ?? {}
  receivableCount.value = cross.receivable_pieces ?? 0
  receivedCount.value = cross.received_pieces ?? 0
  returnedCount.value = cross.returned_pieces ?? 0
  if (manifest.value) await loadManifest(manifest.value.封包编号 ? findPkgId(manifest.value.封包编号) : 0)
}

function findPkgId(no: string): number {
  return packages.value.find((p) => p.封包编号 === no)?.id ?? 0
}

function openSeal() {
  sealForm.目的实验室 = ''
  sealForm.库管员 = ''
  sealForm.sampleText = ''
  sealForm.备注说明 = ''
  sealMessage.value = ''
  showSeal.value = true
}

async function onCreatePackage() {
  sealMessage.value = ''
  const 样品编号列表 = sealForm.sampleText
    .split(/[,，]/).map((s) => s.trim()).filter(Boolean)
  const r = await createDeliveryPackage({
    目的实验室: sealForm.目的实验室,
    库管员: sealForm.库管员,
    样品编号列表,
    备注说明: sealForm.备注说明 || undefined,
  })
  if (!r.ok) { sealMessage.value = r.message; return }
  showSeal.value = false
  await reload()
}

async function onDispatch(pkg: DeliveryPackage) {
  const r = await confirmDispatch(pkg.id)
  if (!r.ok) { alert(r.message); return }
  await reload()
  await viewManifest(pkg)
}

async function onArchive(pkg: DeliveryPackage) {
  const r = await archiveDeliveryPackage(pkg.id)
  if (!r.ok) { alert(r.message); return }
  await reload()
}

async function viewManifest(pkg: DeliveryPackage) {
  const resp = await fetch(`/api/sample-delivery/packages/${pkg.id}/manifest`)
  manifest.value = await resp.json()
  progress.value = await deliveryPackageProgress(pkg.id)
}

async function loadManifest(id: number) {
  if (!id) return
  const resp = await fetch(`/api/sample-delivery/packages/${id}/manifest`)
  manifest.value = await resp.json()
  progress.value = await deliveryPackageProgress(id)
}

async function onPrint(doc: Record<string, any>) {
  const id = findPkgId(doc.封包编号)
  manifest.value = await printDeliveryManifest(id)
  progress.value = await deliveryPackageProgress(id)
  await reload()
}

function openWithdraw(doc: Record<string, any>) {
  Object.assign(changeModal, {
    show: true, mode: 'withdraw', packageId: findPkgId(doc.封包编号),
    样品编号: '', 退运办理方: '', 退运原因: '', message: '',
  })
}

function openReturn(doc: Record<string, any>) {
  Object.assign(changeModal, {
    show: true, mode: 'return', packageId: findPkgId(doc.封包编号),
    样品编号: '', 退运办理方: '', 退运原因: '', message: '',
  })
}

async function onSubmitChange() {
  changeModal.message = ''
  const body = {
    样品编号: changeModal.样品编号,
    退运办理方: changeModal.退运办理方,
    退运原因: changeModal.退运原因 || undefined,
  }
  const r = changeModal.mode === 'withdraw'
    ? await withdrawDeliveryItem(changeModal.packageId, body)
    : await registerDeliveryReturn(changeModal.packageId, body)
  if (!r.ok) { changeModal.message = r.message; return }
  changeModal.show = false
  await reload()
}

async function onTrack() {
  trackResult.value = await trackDeliveryPiece(trackNo.value.trim())
}

async function onReceive() {
  receiveMessage.value = ''
  const r = await receiveDeliveryPiece({
    交割件号: receiveForm.交割件号,
    签收实验室: receiveForm.签收实验室,
    接收人: receiveForm.接收人,
    封包编号: receiveForm.封包编号 || undefined,
  })
  receiveMessage.value = r.message
  await reload()
}

onMounted(reload)
</script>

<style scoped>
.delivery-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 20px; }
.panel { background: #fff; border: 1px solid var(--border-color, #e2e8f0); border-radius: 8px; padding: 16px; }
.panel h3 { margin-top: 0; display: flex; align-items: center; gap: 8px; }
.panel h4 { margin: 16px 0 8px; }
.tag { font-size: 12px; font-weight: 400; color: var(--text-secondary, #4a5568); }
.tag-warn { margin-left: 6px; font-size: 12px; color: #b7791f; background: #faf08933; padding: 1px 6px; border-radius: 4px; }
.abnormal td { background: #fffaf0; }
.inline-form { display: flex; gap: 8px; margin-bottom: 12px; }
.inline-form input { flex: 1; padding: 6px 8px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; }
.stack-form label { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; font-size: 13px; color: var(--text-secondary, #4a5568); }
.stack-form input, .stack-form select { padding: 6px 8px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; }
.sub-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.sub-table th, .sub-table td { border: 1px solid var(--border-color, #e2e8f0); padding: 6px 8px; text-align: left; }
.result-box { background: #f7fafc; border-radius: 6px; padding: 10px; margin-bottom: 12px; }
.result-text, .error-text { font-size: 13px; }
.muted { color: var(--text-secondary, #4a5568); font-size: 13px; }
.progress-box { margin-top: 14px; padding: 10px; background: #ebf8ff; border-radius: 6px; font-size: 13px; }
.modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.35); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: #fff; border-radius: 8px; padding: 24px; width: 480px; max-height: 80vh; overflow-y: auto; }
.create-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
.create-field span { font-size: 13px; color: var(--text-secondary, #4a5568); }
.create-field input, .create-field select { padding: 6px 8px; border: 1px solid var(--border-color, #e2e8f0); border-radius: 4px; font-size: 13px; }
@media (max-width: 960px) { .delivery-grid { grid-template-columns: 1fr; } }
</style>

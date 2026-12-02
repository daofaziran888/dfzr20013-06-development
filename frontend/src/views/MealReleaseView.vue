<template>
  <section class="page meal-release">
    <header class="page-head">
      <div>
        <h2>分餐放行核验</h2>
        <p class="page-desc">
          厨房分餐单按席核验忌口：独立份餐逐席放行，整桌共用菜按全桌范围放行；
          送达台账只追加、晚报不可回改，作废凭证领取即拒。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh" @click="load">刷新分餐单</button>
        <button class="btn ghost" type="button" data-testid="reset" @click="onReset">回到开局</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">独立份餐已送达</span>
        <strong class="stat-value">{{ view?.summary.delivered_count ?? 0 }} 份</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待安排桌次</span>
        <strong class="stat-value">{{ (view?.summary.pending_tables ?? []).join('、') || '无' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">送达台账（含共用菜）</span>
        <strong class="stat-value">{{ view?.summary.ledger_total ?? 0 }} 条</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">传菜回执 / 时钟（秒）</span>
        <strong class="stat-value">{{ view?.summary.receipt_count ?? 0 }} 笔 / {{ view?.clock ?? 0 }}</strong>
      </article>
    </div>

    <p v-if="message" :class="['flash', ok ? 'flash-ok' : 'flash-err']" data-testid="flash">{{ message }}</p>

    <div class="panel-grid">
      <section class="panel">
        <h3>忌口补报（宾客名册 → 分餐单）</h3>
        <form class="inline-form" @submit.prevent="onAllergy">
          <label>桌号<input v-model="allergy.table_no" required /></label>
          <label>席位<input v-model.number="allergy.seat_no" type="number" min="1" required /></label>
          <label>过敏原<input v-model="allergy.allergen" placeholder="花生" required /></label>
          <button class="btn primary" type="submit">补报并停发原拼盘</button>
        </form>
        <p class="hint">补报后：含该过敏原的共用菜整桌停发、该席旧临时单作废并换发安全凭证；已送达记录保持不动。</p>
      </section>

      <section class="panel">
        <h3>领取凭证扫描</h3>
        <form class="inline-form" @submit.prevent="onScan">
          <label>凭证号<input v-model="scanCode" placeholder="V6-4-TMP" required /></label>
          <button class="btn primary" type="submit">扫描</button>
        </form>
        <ul v-if="view?.scan_log.length" class="log-list">
          <li v-for="(item, idx) in view.scan_log.slice(-5)" :key="idx" :class="{ rejected: !item.accepted }">
            {{ item.at }}s · {{ item.code }}（{{ item.table_no }}桌{{ item.seat_no }}号）→
            {{ item.accepted ? '可放行' : '拒绝：' + item.reason }}
          </li>
        </ul>
      </section>

      <section class="panel">
        <h3>厨房：独立密封餐</h3>
        <form class="inline-form" @submit.prevent="onPrepareSealed">
          <label>餐盒编号<input v-model="sealed.box_id" placeholder="B-SAFE" required /></label>
          <label>过敏原（逗号分隔）<input v-model="sealed.allergens" placeholder="留空=不接触" /></label>
          <label>份数<input v-model.number="sealed.qty" type="number" min="1" required /></label>
          <button class="btn primary" type="submit">入库</button>
        </form>
      </section>

      <section class="panel">
        <h3>厨房：安全共用菜确认（替代停发拼盘）</h3>
        <form class="inline-form" @submit.prevent="onConfirmShared">
          <label>桌号<input v-model="shared.table_no" required /></label>
          <label>原菜编号<input v-model="shared.dish_id" placeholder="P-01" required /></label>
          <label>替代菜名<input v-model="shared.replacement_name" required /></label>
          <label>过敏原<input v-model="shared.allergens" placeholder="留空=全桌安全" /></label>
          <button class="btn primary" type="submit">确认并开始 5 分钟计时</button>
        </form>
        <div class="inline-form">
          <button class="btn" type="button" @click="onAdvanceFive">推进 5 分钟</button>
          <span class="hint">安全共用菜确认后须满 5 分钟，整桌复核无忌口方可放行。</span>
        </div>
      </section>

      <section class="panel">
        <h3>独立份餐逐席领取</h3>
        <form class="inline-form" @submit.prevent="onClaim">
          <label>桌号<input v-model="claim.table_no" required /></label>
          <label>席位<input v-model.number="claim.seat_no" type="number" min="1" required /></label>
          <label>凭证号<input v-model="claim.voucher_code" required /></label>
          <button class="btn primary" type="submit">核验领取</button>
        </form>
        <p class="hint">核验链：凭证有效且属本席 → 已同意领取 → 忌口与餐盒不冲突 → 占用在库餐盒，逐席放行。</p>
      </section>

      <section class="panel">
        <h3>整桌共用菜放行 / 合桌等待</h3>
        <form class="inline-form" @submit.prevent="onReleaseShared">
          <label>桌号<input v-model="release.table_no" required /></label>
          <label>替代菜编号<input v-model="release.replacement_id" placeholder="P-01-R" required /></label>
          <button class="btn primary" type="submit">整桌放行</button>
        </form>
        <form class="inline-form" @submit.prevent="onMergeWait">
          <label>桌号<input v-model="mergeTable" required /></label>
          <button class="btn" type="submit">标记可等待合桌开饭</button>
        </form>
      </section>

      <section class="panel panel-wide">
        <h3>传菜员回执（一次只核销一个实际席位的同一份菜）</h3>
        <form class="inline-form" @submit.prevent="onIssueVoucher">
          <label>桌号<input v-model="voucher.table_no" required /></label>
          <label>席位<input v-model.number="voucher.seat_no" type="number" min="1" required /></label>
          <label>范围
            <select v-model="voucher.scope">
              <option value="independent">独立份餐</option>
              <option value="shared">整桌共用菜</option>
            </select>
          </label>
          <label>菜品编号<input v-model="voucher.ref_id" placeholder="B-SAFE-1 / P-01-R" required /></label>
          <button class="btn" type="submit">签收回执凭证</button>
        </form>
        <form class="inline-form" @submit.prevent="onReceipt">
          <label>桌号<input v-model="receipt.table_no" required /></label>
          <label>席位<input v-model.number="receipt.seat_no" type="number" min="1" required /></label>
          <label>菜品编号<input v-model="receipt.dish_ref" required /></label>
          <label>凭证号<input v-model="receipt.voucher_code" required /></label>
          <button class="btn primary" type="submit">回执核销</button>
        </form>
        <p class="hint">原菜与替代菜编号不同、凭证分别签发；同一席位同一菜品重复回执会被拒绝。</p>
      </section>
    </div>

    <template v-if="view">
      <section v-for="table in view.tables" :key="table.table_no" class="table-block">
        <h3>
          {{ table.table_no }} 桌分餐单
          <span class="tag" :class="{ 'tag-warn': table.merge_wait }">
            {{ table.merge_wait ? '可等待合桌开饭' : '正常开饭' }}
          </span>
        </h3>
        <div class="dish-row">
          <span v-for="dish in table.dishes" :key="dish.dish_id" class="dish-chip" :data-status="dish.status">
            {{ dish.name }}（{{ dish.dish_id }}）：{{ dish.status }}
            <template v-if="dish.replacement_for"> · 替代 {{ dish.replacement_for }}</template>
          </span>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>席位</th><th>忌口</th><th>同意密封餐</th><th>有效凭证</th><th>实际已上菜</th><th>放行状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="seat in table.seats" :key="seat.seat_no">
                <td>{{ seat.seat_no }} 号位</td>
                <td :class="{ allergy: seat.allergies.length }">{{ seat.allergies.join('、') || '无' }}</td>
                <td>{{ seat.sealed_consent ? '是' : '否' }}</td>
                <td>{{ seat.active_vouchers.join('、') || '无' }}</td>
                <td>
                  <span v-for="d in seat.deliveries" :key="d.delivery_id" class="delivery-chip">
                    #{{ d.delivery_id }} {{ d.name }}（{{ d.ref_id }}）
                  </span>
                  <span v-if="!seat.deliveries.length" class="muted">—</span>
                </td>
                <td>
                  <span class="tag" :class="seatTagClass(seat)">{{ seatTagText(seat) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="table-block">
        <h3>密封餐盒与实际去向</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>餐盒</th><th>过敏原</th><th>状态</th><th>去向</th></tr></thead>
            <tbody>
              <tr v-for="box in view.boxes" :key="box.box_id">
                <td>{{ box.box_id }}</td>
                <td>{{ box.allergens.join('、') || '不接触忌口食材' }}</td>
                <td>{{ box.status }}</td>
                <td>{{ box.table_no ? `${box.table_no} 桌 ${box.seat_no} 号位` : '在库待领' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="table-block">
        <h3>送达台账（只追加，晚报不可回改）与传菜回执</h3>
        <div class="ledger-cols">
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>#</th><th>时刻</th><th>桌/席</th><th>范围</th><th>菜品</th><th>来源</th></tr></thead>
              <tbody>
                <tr v-for="event in view.delivery_ledger" :key="event.id">
                  <td>{{ event.id }}</td>
                  <td>{{ event.at }}s</td>
                  <td>{{ event.table_no }}桌{{ event.seat_no }}号</td>
                  <td>{{ event.scope === 'shared' ? '整桌共用菜' : '独立份餐' }}</td>
                  <td>{{ event.name }}（{{ event.ref_id }}）</td>
                  <td>{{ event.source }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>回执号</th><th>时刻</th><th>桌/席</th><th>核销菜品</th><th>凭证</th></tr></thead>
              <tbody>
                <tr v-for="r in view.receipts" :key="r.receipt_no">
                  <td>{{ r.receipt_no }}</td>
                  <td>{{ r.at }}s</td>
                  <td>{{ r.table_no }}桌{{ r.seat_no }}号</td>
                  <td>{{ r.dish_ref }}</td>
                  <td>{{ r.voucher_code }}</td>
                </tr>
                <tr v-if="!view.receipts.length"><td colspan="5" class="empty-state">暂无回执</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { mealReleaseApi } from '@/api/meal-release'

type SeatView = {
  seat_no: number
  allergies: string[]
  sealed_consent: boolean
  active_vouchers: string[]
  deliveries: { delivery_id: number; ref_id: string; name: string }[]
}
type TableView = {
  table_no: string
  merge_wait: boolean
  seats: SeatView[]
  dishes: { dish_id: string; name: string; status: string; replacement_for: string | null }[]
}
type ReconcileView = {
  clock: number
  tables: TableView[]
  boxes: { box_id: string; allergens: string[]; status: string; table_no: string | null; seat_no: number | null }[]
  delivery_ledger: {
    id: number; at: number; table_no: string; seat_no: number; scope: string; ref_id: string; name: string; source: string
  }[]
  receipts: { receipt_no: string; at: number; table_no: string; seat_no: number; dish_ref: string; voucher_code: string }[]
  scan_log: { at: number; code: string; table_no: string; seat_no: number; accepted: boolean; reason: string }[]
  summary: { delivered_count: number; pending_tables: string[]; ledger_total: number; receipt_count: number }
}

const view = ref<ReconcileView | null>(null)
const message = ref('')
const ok = ref(true)

const allergy = reactive({ table_no: '6', seat_no: 4, allergen: '花生' })
const scanCode = ref('V6-4-TMP')
const sealed = reactive({ box_id: 'B-SAFE', allergens: '', qty: 3 })
const shared = reactive({ table_no: '6', dish_id: 'P-01', replacement_name: '无花生安全拼盘', allergens: '' })
const claim = reactive({ table_no: '6', seat_no: 3, voucher_code: 'V6-3-TMP' })
const release = reactive({ table_no: '6', replacement_id: 'P-01-R' })
const mergeTable = ref('6')
const voucher = reactive({ table_no: '6', seat_no: 3, scope: 'independent', ref_id: 'B-SAFE-1' })
const receipt = reactive({ table_no: '6', seat_no: 3, dish_ref: 'B-SAFE-1', voucher_code: '' })

function splitAllergens(raw: string): string[] {
  return raw.split(/[,，]/).map((item) => item.trim()).filter(Boolean)
}

function flash(result: { ok: boolean; message: string }) {
  ok.value = result.ok
  message.value = result.message
}

async function run(call: () => Promise<{ ok: boolean; message: string }>) {
  try {
    const result = await call()
    flash(result)
    await load()
  } catch (error) {
    ok.value = false
    message.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function load() {
  const result = await mealReleaseApi.reconcile()
  if (result.ok && result.data) view.value = result.data as unknown as ReconcileView
  else flash(result)
}

function onReset() {
  void run(() => mealReleaseApi.reset(0))
}
function onAllergy() {
  void run(() => mealReleaseApi.reportAllergy(allergy.table_no, allergy.seat_no, allergy.allergen))
}
function onScan() {
  void run(async () => {
    const result = await mealReleaseApi.scan(scanCode.value)
    if (result.ok && result.data) {
      const data = result.data as unknown as { accepted: boolean; reason: string }
      return { ok: data.accepted, message: data.accepted ? '凭证有效，可放行' : `扫描拒绝：${data.reason}` }
    }
    return result
  })
}
function onPrepareSealed() {
  void run(() => mealReleaseApi.prepareSealed(sealed.box_id, splitAllergens(sealed.allergens), sealed.qty))
}
function onConfirmShared() {
  void run(() =>
    mealReleaseApi.confirmShared(
      shared.table_no, shared.dish_id, shared.replacement_name, splitAllergens(shared.allergens),
    ))
}
function onAdvanceFive() {
  void run(() => mealReleaseApi.advanceClock(300))
}
function onClaim() {
  void run(() => mealReleaseApi.claim(claim.table_no, claim.seat_no, claim.voucher_code))
}
function onReleaseShared() {
  void run(() => mealReleaseApi.releaseShared(release.table_no, release.replacement_id))
}
function onMergeWait() {
  void run(() => mealReleaseApi.mergeWait(mergeTable.value, true))
}
function onIssueVoucher() {
  void run(async () => {
    const result = await mealReleaseApi.issueVoucher(
      voucher.table_no, voucher.seat_no, voucher.scope, voucher.ref_id,
    )
    if (result.ok && result.data) {
      receipt.voucher_code = (result.data as unknown as { code: string }).code
    }
    return result
  })
}
function onReceipt() {
  void run(() =>
    mealReleaseApi.receipt(receipt.table_no, receipt.seat_no, receipt.dish_ref, receipt.voucher_code))
}

function seatTagClass(seat: SeatView): string {
  if (seat.allergies.length) return 'tag-danger'
  if (seat.active_vouchers.length) return 'tag-warn'
  return 'tag-ok'
}
function seatTagText(seat: SeatView): string {
  if (seat.allergies.length) return seat.active_vouchers.length ? '忌口席·持安全凭证' : '忌口席·待核验'
  if (seat.active_vouchers.length) return '待上（持有效凭证）'
  return seat.deliveries.length ? '已上菜' : '待安排'
}

onMounted(load)
</script>

<style scoped>
.meal-release .panel-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}
.panel-wide { grid-column: 1 / -1; }
.panel h3 { margin: 0 0 10px; font-size: 14px; }
.inline-form { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin-bottom: 8px; }
.inline-form label { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); gap: 4px; }
.inline-form input, .inline-form select {
  padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; min-width: 120px;
}
.hint { font-size: 12px; color: var(--muted); margin: 4px 0 0; }
.flash { padding: 8px 12px; border-radius: 6px; font-size: 13px; }
.flash-ok { background: #e7f6ec; color: #177245; border: 1px solid #b7e0c4; }
.flash-err { background: #fdecec; color: #b42318; border: 1px solid #f3c2c2; }
.table-block { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 14px; }
.table-block h3 { font-size: 14px; margin: 0 0 10px; display: flex; gap: 8px; align-items: center; }
.dish-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.dish-chip {
  font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border); background: #f8fafc;
}
.dish-chip[data-status='停发'] { background: #fdecec; color: #b42318; border-color: #f3c2c2; }
.dish-chip[data-status='整桌放行'] { background: #e7f6ec; color: #177245; border-color: #b7e0c4; }
.dish-chip[data-status='等待计时'] { background: #fff7e6; color: #ad6800; border-color: #f5d59a; }
.tag { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #eef2f6; }
.tag-ok { background: #e7f6ec; color: #177245; }
.tag-warn { background: #fff7e6; color: #ad6800; }
.tag-danger { background: #fdecec; color: #b42318; }
.allergy { color: #b42318; font-weight: 600; }
.muted { color: var(--muted); }
.delivery-chip {
  display: inline-block; font-size: 12px; background: #f1f5f9; border-radius: 6px;
  padding: 2px 6px; margin: 2px 4px 2px 0;
}
.ledger-cols { display: grid; grid-template-columns: 1.2fr 1fr; gap: 12px; }
.log-list { list-style: none; margin: 8px 0 0; padding: 0; font-size: 12px; max-height: 120px; overflow: auto; }
.log-list li { padding: 3px 0; border-bottom: 1px solid #f0f2f5; }
.log-list li.rejected { color: #b42318; }
@media (max-width: 980px) {
  .meal-release .panel-grid, .ledger-cols { grid-template-columns: 1fr; }
}
</style>

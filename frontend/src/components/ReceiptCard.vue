<template>
  <div class="receipt-card-inner" data-testid="receipt-card">
    <div class="rc-head">
      <code class="rc-no">{{ receipt.receipt_no }}</code>
      <span :class="['badge', receipt.valid ? 'status-ok' : 'status-danger']">
        {{ receipt.valid ? '哈希有效' : '哈希异常' }}
      </span>
      <span class="muted small">核验码 {{ receipt.verify_code }}</span>
      <button class="btn tiny" type="button" :disabled="checking" data-testid="verify-receipt-btn" @click="verify">
        {{ checking ? '核验中…' : '复验回执' }}
      </button>
    </div>
    <dl class="rc-fields">
      <div><dt>关联受理号</dt><dd><code>{{ receipt.accept_no }}</code></dd></div>
      <div v-if="receipt.supplement_no"><dt>补交单</dt><dd><code>{{ receipt.supplement_no }}</code></dd></div>
      <div v-if="receipt.report_no"><dt>关联报告/结论</dt><dd><code>{{ receipt.report_no }}</code></dd></div>
      <div v-if="payload.temperature_basis_used || payload.temperature_basis">
        <dt>温度依据</dt>
        <dd><strong class="orig-reading">{{ payload.temperature_basis_used || payload.temperature_basis }}</strong></dd>
      </div>
      <div v-if="payload.election"><dt>温度选择</dt><dd>{{ payload.election }}（显式）</dd></div>
      <div v-if="payload.decision"><dt>复核结论</dt><dd>{{ payload.decision }}｜可用于新结论：{{ String(payload.usable_for_new_conclusion) }}</dd></div>
      <div v-if="payload.reviewer?.name"><dt>复核人</dt><dd>{{ payload.reviewer.name }}（{{ payload.reviewer.role }}）</dd></div>
      <div><dt>出具时间</dt><dd>{{ receipt.created_at }}</dd></div>
    </dl>
    <p v-if="verifyMessage" :class="verifyOk ? 'ok-text' : 'error-text'" data-testid="receipt-verify-result">{{ verifyMessage }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { archiveApi, type Receipt } from '@/api/archive-service'

const props = defineProps<{ receipt: Receipt }>()
const emit = defineEmits<{ (e: 'verified', receipt: Receipt): void }>()

const checking = ref(false)
const verifyMessage = ref('')
const verifyOk = ref(false)
const payload = computed<Record<string, any>>(() => props.receipt.payload || {})

async function verify() {
  checking.value = true
  verifyMessage.value = ''
  try {
    const r = await archiveApi.verifyReceipt(props.receipt.receipt_no)
    verifyOk.value = r.verified
    verifyMessage.value = r.verified
      ? `回执 ${r.receipt.receipt_no} 载荷哈希与核验码一致，可跟进、可复验`
      : '回执核验失败：载荷与核验码不一致'
    emit('verified', r.receipt)
  } catch (e) {
    verifyOk.value = false
    verifyMessage.value = e instanceof Error ? e.message : '核验失败'
  } finally {
    checking.value = false
  }
}
</script>

<style scoped>
.rc-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rc-no { font-size: 14px; font-weight: 700; color: #1d4ed8; }
.rc-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 4px 16px; margin: 0; }
.rc-fields dt { font-size: 11px; color: var(--muted); }
.rc-fields dd { margin: 0 0 4px; font-size: 13px; }
.btn.tiny { padding: 2px 10px; font-size: 12px; }
.orig-reading { color: #b42318; }
.ok-text { color: #067647; font-size: 12px; margin: 6px 0 0; }
.error-text { color: #b42318; font-size: 12px; margin: 6px 0 0; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; }
.badge.status-ok { background: #ecfdf3; color: #067647; }
.badge.status-danger { background: #fef3f2; color: #b42318; }
</style>

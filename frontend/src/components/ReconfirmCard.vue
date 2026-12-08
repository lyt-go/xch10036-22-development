<template>
  <div class="rc-card" data-testid="reconfirm-card">
    <div class="rc-head">
      <code class="rc-token">{{ entry.token }}</code>
      <span :class="['badge', entry.status === '已确认' ? 'status-ok' : 'status-warn']">{{ entry.status }}</span>
      <span class="muted small">入口 {{ entry.entry_no }}｜新结论 {{ entry.conclusion_report_no }}</span>
    </div>
    <p class="muted small">
      这是尚未签发新结论的可追查重新确认入口；确认只留痕，不会签发报告，也不会把旧存档变成新发布。
    </p>
    <ul v-if="entry.trace?.length" class="trace-list">
      <li v-for="(t, i) in entry.trace" :key="i">
        <span class="trace-ts">{{ t.ts }}</span>
        <span class="trace-action">{{ t.action }}</span>
        <span class="muted small">{{ t.actor_name || t.actor }}<template v-if="t.note">：{{ t.note }}</template></span>
      </li>
    </ul>
    <div class="confirm-row">
      <input v-model="actor" placeholder="确认人 user_id（如 u_zhao）" class="actor-input" data-testid="reconfirm-actor" />
      <input v-model="note" placeholder="重新确认说明（可选）" class="note-input" />
      <button class="btn primary tiny" type="button" :disabled="busy" data-testid="reconfirm-confirm-btn" @click="confirm">
        {{ busy ? '提交中…' : '重新确认并留痕' }}
      </button>
    </div>
    <p v-if="message" :class="ok ? 'ok-text' : 'error-text'">{{ message }}</p>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { archiveApi, type ReconfirmEntry } from '@/api/archive-service'

const props = defineProps<{ entry: ReconfirmEntry }>()
const emit = defineEmits<{ (e: 'confirmed', entry: ReconfirmEntry): void }>()

const actor = ref('u_zhao')
const note = ref('')
const busy = ref(false)
const message = ref('')
const ok = ref(false)

async function confirm() {
  busy.value = true
  message.value = ''
  try {
    const r = await archiveApi.confirmReconfirm(props.entry.token, actor.value || 'u_zhao', note.value || undefined)
    ok.value = true
    message.value = `已留痕：${r.reconfirmation.status}；新结论 ${r.conclusion_report.report_no} 仍为「${r.conclusion_report.status}」`
    note.value = ''
    emit('confirmed', r.reconfirmation)
  } catch (e) {
    ok.value = false
    message.value = e instanceof Error ? e.message : '重新确认失败'
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.rc-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.rc-token { font-size: 13px; font-weight: 700; color: #1d4ed8; background: #eff6ff; padding: 2px 8px; border-radius: 5px; }
.trace-list { list-style: none; padding: 0; margin: 6px 0; max-height: 160px; overflow-y: auto; }
.trace-list li { display: flex; gap: 8px; font-size: 12px; padding: 2px 0; border-bottom: 1px solid #f0f2f5; flex-wrap: wrap; }
.trace-ts { font-family: monospace; color: var(--muted); }
.trace-action { font-weight: 600; color: #1d4ed8; }
.confirm-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
.actor-input, .note-input { border: 1px solid var(--border); border-radius: 6px; padding: 6px 9px; font-size: 12px; }
.actor-input { width: 150px; }
.note-input { flex: 1; min-width: 180px; }
.btn.tiny { padding: 5px 12px; font-size: 12px; }
.ok-text { color: #067647; font-size: 12px; margin: 6px 0 0; }
.error-text { color: #b42318; font-size: 12px; margin: 6px 0 0; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; }
.badge.status-ok { background: #ecfdf3; color: #067647; }
.badge.status-warn { background: #fffaeb; color: #b54708; }
</style>

<template>
  <section class="page archive-page" data-testid="archive-workbench">
    <header class="page-head">
      <div>
        <h2>发布存档与补发复核</h2>
        <p class="page-desc">
          为已发布的同桥预测保存当时用于结论的原预测与监测证据；凭存档受理号幂等建档，
          从旧存档发起补发复核时须显式选择是否沿用原温度，18 度更正另立独立新审核。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="reset-scenario" type="button" @click="resetScenario">
          重置标准场景
        </button>
        <button class="btn primary" data-testid="reload-all" type="button" @click="loadAll">刷新</button>
      </div>
    </header>

    <div class="mode-bar">
      <span class="mode-label">原归档查询状态：</span>
      <button
        v-for="m in modes"
        :key="m.value"
        type="button"
        class="mode-btn"
        :class="{ active: state?.archive_query_mode === m.value, [`mode-${m.value}`]: true }"
        :data-testid="`mode-${m.value}`"
        @click="changeMode(m.value)"
      >
        {{ m.label }}
      </button>
      <span class="mode-hint" v-if="state?.archive_query_mode === 'down'">
        查询已不可用：存档详情接口返回 503，但可凭补发受理号直接复核出回执
      </span>
      <span class="mode-hint warn" v-else-if="state?.archive_query_mode === 'recovering'">
        查询恢复中：存档读数可能短暂不一致，以受理号复核结果为准
      </span>
    </div>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">发布存档</span><strong class="stat-value">{{ state?.counts.archives ?? '-' }}</strong></article>
      <article class="stat-card"><span class="stat-label">待核对清单</span><strong class="stat-value">{{ state?.counts.pending ?? '-' }}</strong></article>
      <article class="stat-card"><span class="stat-label">复核案件</span><strong class="stat-value">{{ state?.counts.cases ?? '-' }}</strong></article>
      <article class="stat-card"><span class="stat-label">复核回执</span><strong class="stat-value">{{ state?.counts.receipts ?? '-' }}</strong></article>
      <article class="stat-card"><span class="stat-label">补交单</span><strong class="stat-value">{{ state?.counts.supplements ?? '-' }}</strong></article>
      <article class="stat-card"><span class="stat-label">待签发新结论</span><strong class="stat-value">{{ state?.counts.new_conclusions ?? '-' }}</strong></article>
    </div>

    <p v-if="error" class="error-banner" data-testid="archive-error">{{ error }}</p>
    <p v-if="notice" class="notice-banner" data-testid="archive-notice">{{ notice }}</p>

    <nav class="tab-bar">
      <button v-for="t in tabs" :key="t.key" type="button" class="tab-btn"
        :class="{ active: tab === t.key }" :data-testid="`tab-${t.key}`" @click="switchTab(t.key)">
        {{ t.label }}
      </button>
    </nav>

    <!-- ============ 发布存档 ============ -->
    <div v-if="tab === 'archives'" class="tab-panel">
      <form class="panel-card form-grid" @submit.prevent="createArchive">
        <h3>选择同桥已审核预测发布，生成发布存档</h3>
        <label>目标桥梁（精确名称/编号，相近桥不会混入）
          <select v-model="createForm.bridge_ref" data-testid="create-archive-bridge" @change="onCreateBridgeChange">
            <option value="">请选择桥梁</option>
            <option v-for="b in bridges" :key="b.bridge_code" :value="b.bridge_code">
              {{ b.bridge_name }}（{{ b.bridge_code }}）
            </option>
          </select>
        </label>
        <label>已审核预测发布
          <select v-model="createForm.prediction_no" data-testid="create-archive-prediction">
            <option value="">请先选择桥梁</option>
            <option v-for="p in predictionsForCreate" :key="p.pred_no" :value="p.pred_no">
              {{ p.pred_no }} {{ p.version }}｜{{ p.status }}/{{ p.audit_status }}｜{{ p.conclusion?.slice(0, 24) }}…
            </option>
          </select>
        </label>
        <label>幂等键（中断重试可留空，按发布版本自然去重）
          <input v-model="createForm.idempotency_key" placeholder="可选，如 release:DAMA-XSG-01@v1" />
        </label>
        <label>首次发布响应
          <select v-model="createForm.delivery">
            <option value="delivered">已送达</option>
            <option value="lost">中断未送达（模拟响应丢失）</option>
          </select>
        </label>
        <div class="form-actions">
          <button class="btn primary" type="submit" :disabled="busy" data-testid="submit-create-archive">受理并存档</button>
          <span class="hint">存档冻结当时用于结论的证据快照；同一发布重试只返回同一受理号</span>
        </div>
      </form>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>存档号</th><th>存档受理号</th><th>桥梁</th><th>预测发布</th><th>状态</th><th>发布响应</th><th>受理时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in archives" :key="a.id" :data-testid="`archive-row-${a.archive_no}`">
              <td>{{ a.archive_no }}</td>
              <td><code>{{ a.accept_no }}</code></td>
              <td>{{ bridgeName(a.bridge_code) }}</td>
              <td>{{ a.pred_no }} {{ a.pred_version }}</td>
              <td><span class="badge status-ok">{{ a.status }}</span></td>
              <td><span :class="['badge', a.delivery_status === '已送达' ? 'status-ok' : 'status-warn']">{{ a.delivery_status }}</span></td>
              <td>{{ a.created_at }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`open-archive-${a.archive_no}`" @click="openArchive(a.archive_no)">查看证据</button>
                <button class="link" type="button" @click="startReissueFromArchive(a.archive_no)">发起补发复核</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="selectedArchive" class="detail-panel" data-testid="archive-detail">
        <div class="detail-head">
          <h3>发布存档 {{ selectedArchive.archive_no }}
            <code class="accept-code">{{ selectedArchive.accept_no }}</code>
          </h3>
          <button class="btn ghost" type="button" @click="selectedArchive = null">关闭</button>
        </div>
        <p v-if="selectedArchive.query_warning" class="warn-text">⚠ {{ selectedArchive.query_warning }}</p>
        <p class="muted">
          桥梁：{{ selectedArchive.bridge?.bridge_name || bridgeName(selectedArchive.bridge_code) }}｜
          预测：{{ selectedArchive.pred_no }} {{ selectedArchive.pred_version }}｜
          存档状态：{{ selectedArchive.status }}｜响应：{{ selectedArchive.delivery_status }}
          <span v-if="selectedArchive.replayed" class="badge status-info">幂等返回{{ selectedArchive.replay_reason ? `（${selectedArchive.replay_reason}）` : '' }}</span>
        </p>
        <h4>当时用于结论的证据快照（不可变）</h4>
        <div class="table-scroll">
          <table class="data-table compact">
            <thead><tr><th>证据编号</th><th>类型</th><th>测点/部位</th><th>冻结读数</th><th>记录人</th><th>采集时间</th><th>归属桥编号</th></tr></thead>
            <tbody>
              <tr v-for="s in selectedArchive.evidence_snapshot" :key="String(s.evidence_no)" data-testid="snapshot-row">
                <td>{{ s.evidence_no }}</td>
                <td>{{ kindLabel(String(s.kind)) }}</td>
                <td>{{ s.location || s.evidence_name }}</td>
                <td><strong class="orig-reading">{{ s.reading_captured }}</strong></td>
                <td>{{ s.recorded_by }}</td>
                <td>{{ s.recorded_at }}</td>
                <td>{{ s.bridge_code }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <h4 v-if="selectedArchive.excluded?.length">已排除的桥名相近 / 跨桥记录（{{ selectedArchive.excluded.length }}）</h4>
        <ul v-if="selectedArchive.excluded?.length" class="excluded-list">
          <li v-for="(e, i) in selectedArchive.excluded" :key="i" class="excluded-item">
            <span class="badge status-danger">未纳入</span>
            <code>{{ e.evidence_no }}</code>
            <span>{{ e.bridge_name }}（{{ e.bridge_code }}）</span>
            <span class="muted">{{ e.reason }}</span>
          </li>
        </ul>
        <div class="detail-actions">
          <button v-if="selectedArchive.pending_item" class="btn" type="button"
            @click="openPending(selectedArchive.pending_item!.item_no)">打开待归档项 {{ selectedArchive.pending_item.item_no }}</button>
          <button class="btn primary" type="button" @click="startReissueFromArchive(selectedArchive.archive_no)">从旧存档发起补发复核</button>
        </div>
      </div>
    </div>

    <!-- ============ 待归档清单 ============ -->
    <div v-if="tab === 'pending'" class="tab-panel">
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>待归档项</th><th>标题</th><th>关联存档</th><th>状态</th><th>核对人</th><th>生成时间</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="i in pending" :key="i.id" :data-testid="`pending-row-${i.item_no}`">
              <td><code>{{ i.item_no }}</code></td>
              <td>{{ i.title }}</td>
              <td><button class="link" type="button" @click="openArchive(i.archive_no)">{{ i.archive_no }}</button></td>
              <td><span :class="['badge', i.status === '已核对' ? 'status-ok' : i.status === '核对异常' ? 'status-danger' : 'status-warn']">{{ i.status }}</span></td>
              <td>{{ i.approver || '—' }}</td>
              <td>{{ i.created_at }}</td>
              <td><button class="link" type="button" :data-testid="`open-pending-${i.item_no}`" @click="openPending(i.item_no)">打开查真实读数</button></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="selectedPending" class="detail-panel" data-testid="pending-detail">
        <div class="detail-head">
          <h3>待归档项 {{ selectedPending.item_no }} <span class="muted">{{ selectedPending.title }}</span></h3>
          <button class="btn ghost" type="button" @click="selectedPending = null">关闭</button>
        </div>
        <h4>保留证据关联：存档原值 vs 监测库当前真实读数</h4>
        <div class="table-scroll">
          <table class="data-table compact">
            <thead><tr><th>证据</th><th>存档冻结读数</th><th>当前真实读数</th><th>是否变化</th><th>核实状态</th></tr></thead>
            <tbody>
              <tr v-for="r in selectedPending.readings" :key="r.evidence_no" :class="{ 'row-changed': r.temperature_changed }" data-testid="reading-row">
                <td><code>{{ r.evidence_no }}</code><div class="muted small">{{ r.evidence_name }}</div></td>
                <td><strong>{{ r.archived_reading ?? '—' }}</strong></td>
                <td><strong>{{ r.live_reading ?? '—' }}</strong></td>
                <td>
                  <span v-if="r.temperature_changed" class="badge status-danger">已更正</span>
                  <span v-else class="badge status-ok">一致</span>
                </td>
                <td>{{ r.verification_status || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="verify-row">
          <input v-model="pendingNote" placeholder="核对备注（可选）" class="note-input" />
          <button class="btn primary" type="button" :disabled="busy" data-testid="pending-pass"
            @click="verifyPending('pass')">核对通过（审批者 u_li）</button>
          <button class="btn" type="button" :disabled="busy" data-testid="pending-fail"
            @click="verifyPending('fail')">标记核对异常</button>
        </div>
        <p v-if="selectedPending.review_note" class="muted">核对备注：{{ selectedPending.review_note }}（{{ selectedPending.approver }} @ {{ selectedPending.reviewed_at }}）</p>
      </div>
    </div>

    <!-- ============ 补发复核 ============ -->
    <div v-if="tab === 'cases'" class="tab-panel">
      <form class="panel-card form-grid" @submit.prevent="startCase">
        <h3>发起复核案件</h3>
        <label>复核类型
          <select v-model="caseStartForm.kind" data-testid="case-kind">
            <option value="reissue_21">reissue_21：从旧存档补发，显式沿用原温度（21°C）</option>
            <option value="new_18">new_18：为更正后 18°C 材料发起独立新审核</option>
          </select>
        </label>
        <label v-if="caseStartForm.kind === 'reissue_21'">依据旧发布存档
          <select v-model="caseStartForm.archive_no" data-testid="case-archive">
            <option value="">请选择存档</option>
            <option v-for="a in archives" :key="a.archive_no" :value="a.archive_no">{{ a.archive_no }}（{{ a.accept_no }}）{{ bridgeName(a.bridge_code) }}</option>
          </select>
        </label>
        <label v-else>目标桥梁
          <select v-model="caseStartForm.bridge_ref" data-testid="case-bridge">
            <option value="">请选择桥梁</option>
            <option v-for="b in bridges" :key="b.bridge_code" :value="b.bridge_code">{{ b.bridge_name }}（{{ b.bridge_code }}）</option>
          </select>
        </label>
        <label>发起人
          <select v-model="caseStartForm.initiator">
            <option value="u_lin">林岚（归档复核员）</option>
            <option value="u_zhang">张丰龙（预测审核人）</option>
          </select>
        </label>
        <label>幂等键（可选）
          <input v-model="caseStartForm.idempotency_key" placeholder="重试时保持同一键" />
        </label>
        <div class="form-actions">
          <button class="btn primary" type="submit" :disabled="busy" data-testid="submit-start-case">取得补发受理号并立案</button>
        </div>
      </form>

      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>复核案件</th><th>补发受理号</th><th>类型</th><th>旧存档/桥梁</th><th>原报告</th><th>状态</th><th>剩余可审核人</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="c in cases" :key="c.id" :data-testid="`case-row-${c.case_no}`">
              <td><code>{{ c.case_no }}</code></td>
              <td><code>{{ c.accept_no }}</code></td>
              <td>{{ c.kind === 'reissue_21' ? '21度补发' : '18度独立新审' }}</td>
              <td>{{ c.archive_no || bridgeName(c.bridge_code) }}</td>
              <td>{{ c.original_report_no || '—' }}</td>
              <td><span class="badge" :class="caseStatusClass(c.status)">{{ c.status }}</span></td>
              <td>{{ c.remaining_reviewers.map((r) => r.name).join('、') || '—' }}</td>
              <td><button class="link" type="button" :data-testid="`open-case-${c.case_no}`" @click="openCase(c.case_no)">进入复核</button></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="caseDetail" class="detail-panel case-detail" data-testid="case-detail">
        <div class="detail-head">
          <h3>
            {{ caseDetail.case_no }}
            <code class="accept-code" data-testid="case-accept-no">{{ caseDetail.accept_no }}</code>
            <span class="badge" :class="caseStatusClass(caseDetail.status)">{{ caseDetail.status }}</span>
          </h3>
          <div class="head-actions">
            <button class="btn" type="button" data-testid="verify-acceptance" @click="verifyAcceptance(caseDetail.accept_no)">核验受理号</button>
            <button class="btn ghost" type="button" @click="caseDetail = null">关闭</button>
          </div>
        </div>
        <p class="muted">{{ caseDetail.kind_label }}｜发起人 {{ caseDetail.initiator }}｜原报告 {{ caseDetail.original_report_no || '—' }}</p>
        <p v-if="acceptanceVerify" class="ok-text" data-testid="acceptance-verify-result">✓ {{ acceptanceVerify.message }}</p>

        <div v-if="caseDetail.conflicts.length" class="conflict-box" data-testid="conflict-box">
          <h4>冲突 / 并列材料</h4>
          <div v-for="(cf, i) in caseDetail.conflicts" :key="i" class="conflict-item">
            <span class="badge status-danger">{{ cf.type }}</span>
            <span v-if="cf.archive_value">存档原值 <strong>{{ cf.archive_value }}</strong> → 当前读数 <strong>{{ cf.live_value }}</strong>（{{ cf.resolution_hint }}）</span>
            <span v-else>{{ cf.message }}</span>
          </div>
        </div>

        <div class="case-grid">
          <div class="case-col">
            <h4>复核申请（{{ caseDetail.applications.length }}）</h4>
            <div v-for="a in caseDetail.applications" :key="a.app_no" class="app-card" :data-testid="`app-${a.app_no}`">
              <div class="app-head">
                <span class="badge" :class="a.app_type === 'continue_original_temperature' ? 'status-info' : 'status-warn'">
                  {{ a.app_type === 'continue_original_temperature' ? '沿用原温度申请' : '新证据申请' }}
                </span>
                <span class="muted small">{{ a.app_no }}｜{{ a.submitted_by }}｜{{ a.submitted_at }}</span>
              </div>
              <p v-if="a.app_type === 'continue_original_temperature'">
                显式选择：<strong>{{ a.election }}</strong>；系统从旧存档挂载原值
                <strong class="orig-reading">{{ a.reading_text }}</strong>（{{ a.temperature_c }}°C）
              </p>
              <p v-else>
                证据 <code>{{ a.evidence_no }}</code> 读数 <strong>{{ a.reading_text }}</strong>（{{ a.temperature_c }}°C）
                <span :class="['badge', a.verified ? 'status-ok' : 'status-warn']">{{ a.verified ? '已核实' : '待核实' }}</span>
                <span class="muted">状态：{{ a.status }}</span>
              </p>
              <p v-if="a.note" class="muted small">备注：{{ a.note }}</p>
            </div>

            <div v-if="!hasContinueApp" class="election-card" data-testid="election-card">
              <p>补发 21 度旧报告前，归档员必须<strong>实际选择</strong>是否继续使用旧存档原温度；存档只保证原值可见，不会自动沿用。</p>
              <button class="btn primary" type="button" :disabled="busy" data-testid="choose-original-21"
                @click="chooseContinueOriginal">我明确选择：继续使用存档原温度 21°C</button>
            </div>

            <form class="inline-form" @submit.prevent="submitNewEvidence">
              <h5>登记 / 接收已核实新证据（如更正后的 18°C）</h5>
              <select v-model="appForm.evidence_no" data-testid="new-evidence-select">
                <option value="">选择温度证据</option>
                <option v-for="e in temperatureEvidence" :key="e.evidence_no" :value="e.evidence_no">
                  {{ e.evidence_no }}｜当前 {{ e.current_reading_text }}｜{{ e.verification_status }}
                </option>
              </select>
              <input v-model="appForm.note" placeholder="说明（可选）" />
              <button class="btn" type="submit" :disabled="busy" data-testid="submit-new-evidence">提交新证据申请</button>
            </form>

            <form class="inline-form correction-form" @submit.prevent="correctTemperature">
              <h5>监测员更正温度（21 → 18 等），更正只改 live 读数，不动存档快照</h5>
              <select v-model="correctionForm.evidence_no">
                <option v-for="e in temperatureEvidence" :key="e.evidence_no" :value="e.evidence_no">
                  {{ e.evidence_no }}（当前 {{ e.current_reading_text }}）
                </option>
              </select>
              <input v-model.number="correctionForm.temperature_c" type="number" step="0.1" placeholder="新温度" data-testid="correction-value" />
              <input v-model="correctionForm.reason" placeholder="更正原因" />
              <button class="btn" type="submit" :disabled="busy" data-testid="submit-correction">生效更正（核实）</button>
            </form>
          </div>

          <div class="case-col">
            <h4>复核面板与剩余可审核人</h4>
            <ul class="reviewer-list">
              <li v-for="r in caseDetail.reviewers" :key="r.user_id" :class="{ reviewed: r.has_reviewed }" data-testid="reviewer-item">
                <span class="reviewer-name">{{ r.name }}</span>
                <span class="muted small">{{ r.role }}</span>
                <span :class="['badge', r.has_reviewed ? 'status-ok' : 'status-warn']">
                  {{ r.has_reviewed ? '已审核' : '可审核' }}
                </span>
              </li>
            </ul>
            <p class="muted small" data-testid="remaining-reviewers">
              还有谁可以审核：{{ caseDetail.remaining_reviewers.map((r) => `${r.name}（${r.user_id}）`).join('、') || '无（面板均已办理）' }}
            </p>

            <form class="review-form panel-card" @submit.prevent="submitReview">
              <h5>提交复核结论</h5>
              <label>审核人
                <select v-model="reviewForm.reviewer_id" data-testid="reviewer-select">
                  <option v-for="r in caseDetail.reviewers" :key="r.user_id" :value="r.user_id">
                    {{ r.name }}（{{ r.role }}）{{ r.has_reviewed ? '·已办理（重试将幂等返回）' : '' }}
                  </option>
                </select>
              </label>
              <label>结论
                <select v-model="reviewForm.decision" data-testid="review-decision">
                  <option value="approve">复核通过（21案：当场补交并出回执；18案：生成待签发新结论）</option>
                  <option value="reject">复核驳回</option>
                </select>
              </label>
              <label class="check-line">
                <input type="checkbox" v-model="reviewForm.usable" /> 确认该温度依据可用于新结论
              </label>
              <label class="check-line">
                <input type="checkbox" v-model="reviewForm.byAcceptance" />
                归档查询不可用，凭补发受理号 {{ caseDetail.accept_no }} 办理
              </label>
              <input v-model="reviewForm.note" placeholder="复核意见（可选）" />
              <button class="btn primary" type="submit" :disabled="busy" data-testid="submit-review">
                {{ caseDetail.receipt ? '再次提交（同人重试幂等 / 新人会签）' : '实际复核并出具结果' }}
              </button>
            </form>

            <div v-if="reviewOutput" class="receipt-card" data-testid="review-output">
              <h5>复核结果</h5>
              <p v-if="reviewOutput.replayed" class="ok-text">↻ 断线重试命中唯一受理：未新增补交或发布。</p>
              <p v-else-if="reviewOutput.countersign" class="ok-text">✓ 已追加会签意见，原回执与补交唯一。</p>
              <p v-else class="ok-text">✓ {{ reviewOutput.message || '复核完成' }}</p>
              <template v-if="reviewOutput.review_result?.receipt">
                <ReceiptCard :receipt="reviewOutput.review_result.receipt" @verified="onReceiptVerified" />
              </template>
              <div v-if="reviewOutput.review_result?.new_conclusion" class="new-conclusion-box">
                <p>新结论：<code>{{ reviewOutput.review_result.new_conclusion.report_no }}</code>
                  <span class="badge status-warn">{{ reviewOutput.review_result.new_conclusion.status }}</span>
                  温度依据 {{ reviewOutput.review_result.new_conclusion.temperature_basis }}</p>
                <ReconfirmCard :entry="reviewOutput.review_result.reconfirmation" @confirmed="onReconfirmConfirmed" />
              </div>
            </div>

            <div v-if="caseDetail.receipt && !reviewOutput" class="receipt-card">
              <h5>已出具回执</h5>
              <ReceiptCard :receipt="caseDetail.receipt" @verified="onReceiptVerified" />
            </div>
            <div v-if="caseDetail.reconfirmation && !reviewOutput?.review_result?.reconfirmation" class="receipt-card">
              <h5>新结论重新确认入口</h5>
              <ReconfirmCard :entry="caseDetail.reconfirmation" @confirmed="onReconfirmConfirmed" />
            </div>

            <h4>办理轨迹</h4>
            <ol class="event-timeline">
              <li v-for="(e, i) in caseDetail.events.slice(0, 20)" :key="i">
                <span class="event-time">{{ e.ts }}</span>
                <span class="event-kind">{{ e.kind }}</span>
                <span class="muted small">{{ e.actor }}</span>
              </li>
            </ol>
          </div>
        </div>
      </div>
    </div>

    <!-- ============ 报告与资格 ============ -->
    <div v-if="tab === 'reports'" class="tab-panel">
      <form class="panel-card inline-form" @submit.prevent="loadEligibility">
        <label>桥梁资格核对
          <select v-model="eligibilityBridge" data-testid="eligibility-bridge">
            <option v-for="b in bridges" :key="b.bridge_code" :value="b.bridge_code">{{ b.bridge_name }}</option>
          </select>
        </label>
        <button class="btn primary" type="submit">分别核对已发布 / 待审资格</button>
      </form>

      <div v-if="eligibility" class="elig-grid" data-testid="eligibility-panel">
        <div class="elig-col">
          <h3>已正式签发（不可改写）</h3>
          <div v-for="p in eligibility.published" :key="p.report_no" class="report-card issued">
            <div class="app-head"><code>{{ p.report_no }}</code><span class="badge status-ok">{{ p.status }}</span></div>
            <p>温度依据：<strong class="orig-reading">{{ p.temperature_basis }}</strong>｜签发人 {{ p.signer }}｜{{ p.issued_at }}</p>
            <p class="muted small">can_modify_original = {{ String(p.can_modify_original) }}：18 度新审核不得修改原签发</p>
          </div>
          <p v-if="!eligibility.published.length" class="muted">无已签发报告</p>
        </div>
        <div class="elig-col">
          <h3>待审 / 待签发新结论</h3>
          <div v-for="p in eligibility.pending_review.conclusions" :key="p.report_no" class="report-card draft">
            <div class="app-head"><code>{{ p.report_no }}</code><span class="badge status-warn">{{ p.status }}</span></div>
            <p>温度依据：<strong>{{ p.temperature_basis }}</strong>｜追溯原报告 {{ p.supersedes_report_no || '—' }}</p>
            <p class="muted small">需要重新确认后才能进入签发流程；旧存档本身不是发布</p>
          </div>
          <p v-if="!eligibility.pending_review.conclusions.length" class="muted">暂无待签发新结论</p>
          <h4>在办复核案件</h4>
          <ul>
            <li v-for="c in eligibility.pending_review.cases" :key="c.case_no">
              <button class="link" type="button" @click="openCaseFromReports(c.case_no)">{{ c.case_no }}（{{ c.accept_no }}）</button>
              <span class="badge" :class="caseStatusClass(c.status)">{{ c.status }}</span>
            </li>
          </ul>
        </div>
      </div>

      <h3>评估报告与补交记录</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>报告编号</th><th>桥梁</th><th>版本</th><th>状态</th><th>温度依据</th><th>编制/签发</th><th>补交数</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="r in reports" :key="r.id" :data-testid="`report-row-${r.report_no}`">
              <td><code>{{ r.report_no }}</code></td>
              <td>{{ bridgeName(r.bridge_code) }}</td>
              <td>{{ r.version_label }}</td>
              <td><span class="badge" :class="r.status === '已签发' ? 'status-ok' : 'status-warn'">{{ r.status }}</span></td>
              <td><strong>{{ r.temperature_basis }}</strong></td>
              <td>{{ r.author }} / {{ r.signer || '—' }}</td>
              <td>{{ r.supplements.length }}</td>
              <td><button class="link" type="button" @click="selectedReport = r">查看</button></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="selectedReport" class="detail-panel">
        <div class="detail-head">
          <h3>{{ selectedReport.report_no }} <span class="badge" :class="selectedReport.status === '已签发' ? 'status-ok' : 'status-warn'">{{ selectedReport.status }}</span></h3>
          <button class="btn ghost" type="button" @click="selectedReport = null">关闭</button>
        </div>
        <p><strong>结论：</strong>{{ selectedReport.conclusion }}</p>
        <h4>补交记录（{{ selectedReport.supplements.length }}）</h4>
        <ul v-if="selectedReport.supplements.length" class="supplement-list">
          <li v-for="s in selectedReport.supplements" :key="String(s.supplement_no)">
            <code>{{ s.supplement_no }}</code>｜受理号 <code>{{ s.accept_no }}</code>｜温度依据 {{ s.temperature_basis }}｜{{ s.created_at }}
            <p class="muted small">{{ s.content }}</p>
          </li>
        </ul>
        <p v-else class="muted">暂无补交记录</p>
      </div>

      <div class="panel-card verify-tool">
        <h3>核验工具</h3>
        <div class="inline-form">
          <input v-model="verifyTool.acceptNo" placeholder="补发受理号 BF-… 或存档受理号 AC-…" />
          <button class="btn" type="button" @click="runVerifyAcceptance">核验受理号</button>
          <input v-model="verifyTool.receiptNo" placeholder="复核回执号 HZ-…" />
          <button class="btn" type="button" @click="runVerifyReceipt">核验回执哈希</button>
        </div>
        <pre v-if="verifyTool.result" class="verify-result" data-testid="verify-tool-result">{{ verifyTool.result }}</pre>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  archiveApi,
  type ArchiveItem,
  type ArchiveState,
  type Bridge,
  type CaseItem,
  type Evidence,
  type PendingItem,
  type Receipt,
  type ReconfirmEntry,
  type ReportItem,
} from '@/api/archive-service'
import ReceiptCard from '@/components/ReceiptCard.vue'
import ReconfirmCard from '@/components/ReconfirmCard.vue'

type TabKey = 'archives' | 'pending' | 'cases' | 'reports'

const tabs: Array<{ key: TabKey; label: string }> = [
  { key: 'archives', label: '发布存档' },
  { key: 'pending', label: '待归档清单' },
  { key: 'cases', label: '补发复核' },
  { key: 'reports', label: '报告与资格' },
]
const modes = [
  { value: 'normal', label: '查询正常' },
  { value: 'recovering', label: '查询恢复中' },
  { value: 'down', label: '查询未恢复' },
] as const

const tab = ref<TabKey>('archives')
const busy = ref(false)
const error = ref('')
const notice = ref('')

const state = ref<ArchiveState | null>(null)
const bridges = ref<Bridge[]>([])
const archives = ref<ArchiveItem[]>([])
const pending = ref<PendingItem[]>([])
const cases = ref<CaseItem[]>([])
const reports = ref<ReportItem[]>([])
const evidenceList = ref<Evidence[]>([])

const selectedArchive = ref<ArchiveItem | null>(null)
const selectedPending = ref<PendingItem | null>(null)
const caseDetail = ref<CaseItem | null>(null)
const selectedReport = ref<ReportItem | null>(null)
const eligibilityBridge = ref('BRID-XSG-01')
const eligibility = ref<Record<string, any> | null>(null)

const predictionsForCreate = ref<Array<Record<string, any>>>([])
const createForm = ref({
  bridge_ref: '',
  prediction_no: '',
  idempotency_key: '',
  delivery: 'delivered',
  actor: 'u_lin',
})
const pendingNote = ref('')

const caseStartForm = ref({
  kind: 'reissue_21' as 'reissue_21' | 'new_18',
  archive_no: '',
  bridge_ref: 'BRID-XSG-01',
  initiator: 'u_lin',
  idempotency_key: '',
})

const appForm = ref({ evidence_no: 'TEMP-XSG-01', note: '' })
const correctionForm = ref({ evidence_no: 'TEMP-XSG-01', temperature_c: 18, reason: '传感器标定修正' })
const reviewForm = ref({
  reviewer_id: 'u_lin',
  decision: 'approve',
  note: '',
  usable: true,
  byAcceptance: false,
})
const reviewOutput = ref<Record<string, any> | null>(null)
const acceptanceVerify = ref<Record<string, any> | null>(null)

const verifyTool = ref({ acceptNo: '', receiptNo: '', result: '' })

const temperatureEvidence = computed(() =>
  evidenceList.value.filter((e) => e.kind === 'temperature'))
const hasContinueApp = computed(() =>
  !!caseDetail.value?.applications.some((a) => a.app_type === 'continue_original_temperature'))

let noticeTimer: ReturnType<typeof setTimeout> | undefined
function showNotice(message: string) {
  notice.value = message
  if (noticeTimer) clearTimeout(noticeTimer)
  noticeTimer = setTimeout(() => { notice.value = '' }, 6000)
}
function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : String(e)
}
function clearMessages() {
  error.value = ''
}

function bridgeName(code: string): string {
  return bridges.value.find((b) => b.bridge_code === code)?.bridge_name || code
}
function kindLabel(kind: string): string {
  return ({ temperature: '温度', cable_force: '索力', crack: '裂缝' } as Record<string, string>)[kind] || kind
}
function caseStatusClass(status: string): string {
  if (status === '已回执' || status === '已核对') return 'status-ok'
  if (status === '已驳回' || status === '核对异常') return 'status-danger'
  if (status === '待重新确认') return 'status-info'
  return 'status-warn'
}

async function loadState() {
  const r = await archiveApi.overview()
  state.value = r.state
}
async function loadBase() {
  const [b, a, p, c, r] = await Promise.all([
    archiveApi.bridges(),
    archiveApi.archives(),
    archiveApi.pending(),
    archiveApi.cases(),
    archiveApi.reports(),
  ])
  bridges.value = b.items
  archives.value = a.items
  pending.value = p.items
  cases.value = c.items
  reports.value = r.items
  if (!eligibilityBridge.value) eligibilityBridge.value = bridges.value[0]?.bridge_code || ''
}
async function loadEvidence(bridgeCode?: string) {
  const r = await archiveApi.evidence(bridgeCode || caseDetail.value?.bridge_code || undefined)
  evidenceList.value = r.items
}
async function loadAll() {
  clearMessages()
  busy.value = true
  try {
    await loadState()
    await loadBase()
    await loadEvidence()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

function switchTab(key: TabKey) {
  tab.value = key
  clearMessages()
  if (key === 'reports' && !eligibility.value) void loadEligibility()
}

async function changeMode(mode: string) {
  clearMessages()
  try {
    const r = await archiveApi.setQueryMode(mode)
    state.value = r.state
    showNotice(`归档查询状态已切换为「${r.state.archive_query_mode_label}」`)
  } catch (e) {
    fail(e)
  }
}

async function resetScenario() {
  if (!window.confirm('重置为标准复核场景？当前演练产生的案件、回执与结论将被清空。')) return
  clearMessages()
  busy.value = true
  try {
    const r = await archiveApi.resetScenario()
    state.value = r.state
    selectedArchive.value = null
    selectedPending.value = null
    caseDetail.value = null
    reviewOutput.value = null
    eligibility.value = null
    await loadBase()
    await loadEvidence('BRID-XSG-01')
    showNotice('已恢复标准场景：21°C 存档 ARCH-2026-0001、待归档项 PEND-2026-0001、原报告 REPO-XSG-2026-001')
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function onCreateBridgeChange() {
  createForm.value.prediction_no = ''
  predictionsForCreate.value = []
  if (!createForm.value.bridge_ref) return
  const r = await archiveApi.predictions(createForm.value.bridge_ref)
  predictionsForCreate.value = r.items.filter((p) => p.audit_status === '已审核' || p.status === '已发布')
}

async function createArchive() {
  clearMessages()
  if (!createForm.value.bridge_ref || !createForm.value.prediction_no) {
    error.value = '请选择目标桥梁与同桥已审核预测发布'
    return
  }
  busy.value = true
  try {
    const r = await archiveApi.createArchive({
      bridge_ref: createForm.value.bridge_ref,
      prediction_no: createForm.value.prediction_no,
      idempotency_key: createForm.value.idempotency_key || undefined,
      delivery: createForm.value.delivery,
      actor: createForm.value.actor,
    })
    showNotice(r.replayed
      ? `重试命中已受理存档 ${r.archive.archive_no} / ${r.archive.accept_no}，未重复建档`
      : `存档已受理：${r.archive.archive_no} / ${r.archive.accept_no}，待归档项 ${r.archive.pending_item?.item_no}`)
    await loadBase()
    await loadState()
    await openArchive(r.archive.archive_no)
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function openArchive(no: string) {
  clearMessages()
  try {
    const r = await archiveApi.archive(no)
    selectedArchive.value = r.item
    tab.value = 'archives'
  } catch (e) {
    fail(e)
  }
}

async function openPending(no: string) {
  clearMessages()
  try {
    const r = await archiveApi.pendingItem(no)
    selectedPending.value = r.item
    pendingNote.value = ''
    tab.value = 'pending'
  } catch (e) {
    fail(e)
  }
}

async function verifyPending(decision: 'pass' | 'fail') {
  if (!selectedPending.value) return
  busy.value = true
  clearMessages()
  try {
    const r = await archiveApi.verifyPending(
      selectedPending.value.item_no, 'u_li', decision, pendingNote.value || undefined)
    selectedPending.value = r.item
    await loadBase()
    await loadState()
    showNotice(`待归档项 ${r.item.item_no} 已${decision === 'pass' ? '核对通过' : '标记异常'}`)
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function startReissueFromArchive(archiveNo: string) {
  caseStartForm.value.kind = 'reissue_21'
  caseStartForm.value.archive_no = archiveNo
  tab.value = 'cases'
  await startCase()
}

async function startCase() {
  clearMessages()
  const body: Record<string, unknown> = {
    kind: caseStartForm.value.kind,
    initiator: caseStartForm.value.initiator,
    idempotency_key: caseStartForm.value.idempotency_key || undefined,
  }
  if (caseStartForm.value.kind === 'reissue_21') {
    if (!caseStartForm.value.archive_no) {
      error.value = '请选择要重开的旧发布存档'
      return
    }
    body.archive_no = caseStartForm.value.archive_no
  } else {
    if (!caseStartForm.value.bridge_ref) {
      error.value = '请选择 18 度新审核的目标桥梁'
      return
    }
    body.bridge_ref = caseStartForm.value.bridge_ref
  }
  busy.value = true
  try {
    const r = await archiveApi.startCase(body)
    showNotice(r.replayed
      ? `幂等命中已有案件 ${r.case.case_no}，受理号 ${r.case.accept_no}`
      : `已立案 ${r.case.case_no}，补发受理号 ${r.case.accept_no}（可核验）`)
    await loadBase()
    await loadState()
    await openCase(r.case.case_no)
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function openCase(no: string) {
  clearMessages()
  reviewOutput.value = null
  acceptanceVerify.value = null
  try {
    const r = await archiveApi.caseDetail(no)
    caseDetail.value = r.item
    tab.value = 'cases'
    await loadEvidence(r.item.bridge_code)
    appForm.value.evidence_no = temperatureEvidence.value[0]?.evidence_no || ''
    correctionForm.value.evidence_no = appForm.value.evidence_no
    const remaining = r.item.remaining_reviewers
    reviewForm.value.reviewer_id = remaining[0]?.user_id || r.item.reviewer_user_ids[0] || 'u_lin'
  } catch (e) {
    fail(e)
  }
}

async function openCaseFromReports(no: string) {
  tab.value = 'cases'
  await openCase(no)
}

async function chooseContinueOriginal() {
  if (!caseDetail.value) return
  busy.value = true
  clearMessages()
  try {
    await archiveApi.submitApplication(caseDetail.value.case_no, {
      app_type: 'continue_original_temperature',
      actor: 'u_lin',
      election: 'continue_original',
      note: '归档员从旧存档发起补发时明确选择继续采用原温度',
    })
    showNotice('已记录显式选择：继续使用旧存档原温度 21°C（存档快照原值不可变）')
    await refreshCase()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function submitNewEvidence() {
  if (!caseDetail.value || !appForm.value.evidence_no) {
    error.value = '请选择新证据记录'
    return
  }
  busy.value = true
  clearMessages()
  try {
    await archiveApi.submitApplication(caseDetail.value.case_no, {
      app_type: 'new_evidence',
      actor: 'u_zhang',
      evidence_no: appForm.value.evidence_no,
      note: appForm.value.note || undefined,
    })
    showNotice('新证据申请已进入同一复核案件（已核实读数会随证据状态展示）')
    appForm.value.note = ''
    await refreshCase()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function correctTemperature() {
  if (!correctionForm.value.evidence_no || correctionForm.value.temperature_c === undefined) {
    error.value = '请选择证据并填写新温度'
    return
  }
  busy.value = true
  clearMessages()
  try {
    const r = await archiveApi.correctEvidence(correctionForm.value.evidence_no, {
      temperature_c: correctionForm.value.temperature_c,
      actor: 'u_zhou',
      reason: correctionForm.value.reason,
      verifier: 'u_zhao',
      verify: true,
    })
    showNotice(`温度已更正并核实为 ${r.item.current_reading_text}；旧存档快照仍保留原值`)
    await loadEvidence(caseDetail.value?.bridge_code)
    await refreshCase()
    await loadBase()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function submitReview() {
  if (!caseDetail.value) return
  busy.value = true
  clearMessages()
  const body = {
    reviewer_id: reviewForm.value.reviewer_id,
    decision: reviewForm.value.decision,
    note: reviewForm.value.note || undefined,
    usable_for_new_conclusion: reviewForm.value.usable,
  }
  try {
    const pathNo = reviewForm.value.byAcceptance
      ? caseDetail.value.accept_no
      : caseDetail.value.case_no
    const fn = reviewForm.value.byAcceptance
      ? archiveApi.reviewByAcceptance
      : archiveApi.reviewCase
    const r = await fn(pathNo, body)
    reviewOutput.value = r
    showNotice(r.replayed ? '重试幂等：返回原回执，未新增补交/发布' : '复核办理完成，结果可跟进、可核验')
    reviewForm.value.note = ''
    await refreshCase()
    await loadBase()
    await loadState()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}

async function refreshCase() {
  if (!caseDetail.value) return
  const r = await archiveApi.caseDetail(caseDetail.value.case_no)
  caseDetail.value = r.item
  await loadEvidence(r.item.bridge_code)
}

async function verifyAcceptance(no: string) {
  clearMessages()
  try {
    const r = await archiveApi.verifyAcceptance(no)
    acceptanceVerify.value = r.item
    showNotice(`受理号核验通过：${r.item.message}`)
  } catch (e) {
    fail(e)
  }
}

function onReceiptVerified(receipt: Receipt) {
  showNotice(receipt.valid ? `回执 ${receipt.receipt_no} 哈希核验通过` : '回执核验失败')
}

async function onReconfirmConfirmed(entry: ReconfirmEntry) {
  showNotice(`重新确认已留痕（${entry.status}）；新结论仍为待签发，原 21 度签发不变`)
  await refreshCase()
  await loadBase()
}

async function loadEligibility() {
  clearMessages()
  try {
    const r = await archiveApi.eligibility(eligibilityBridge.value)
    eligibility.value = r.eligibility
  } catch (e) {
    fail(e)
  }
}

async function runVerifyAcceptance() {
  if (!verifyTool.value.acceptNo) return
  try {
    const r = await archiveApi.verifyAcceptance(verifyTool.value.acceptNo.trim())
    verifyTool.value.result = JSON.stringify(r.item, null, 2)
  } catch (e) {
    verifyTool.value.result = e instanceof Error ? e.message : String(e)
  }
}

async function runVerifyReceipt() {
  if (!verifyTool.value.receiptNo) return
  try {
    const r = await archiveApi.verifyReceipt(verifyTool.value.receiptNo.trim())
    verifyTool.value.result = JSON.stringify({ verified: r.verified, receipt_no: r.receipt.receipt_no, verify_code: r.receipt.verify_code }, null, 2)
  } catch (e) {
    verifyTool.value.result = e instanceof Error ? e.message : String(e)
  }
}

onMounted(loadAll)
</script>

<style scoped>
.mode-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
.mode-label { font-size: 13px; color: var(--muted); font-weight: 600; }
.mode-btn { border: 1px solid var(--border); background: #fff; border-radius: 999px; padding: 4px 14px; font-size: 12px; cursor: pointer; }
.mode-btn.active { color: #fff; border-color: var(--brand); background: var(--brand); }
.mode-btn.mode-down.active { background: #b42318; border-color: #b42318; }
.mode-btn.mode-recovering.active { background: #b54708; border-color: #b54708; }
.mode-hint { font-size: 12px; color: #b42318; }
.mode-hint.warn { color: #b54708; }
.error-banner { background: #fef3f2; border: 1px solid #fecdca; color: #b42318; padding: 8px 12px; border-radius: 8px; font-size: 13px; }
.notice-banner { background: #ecfdf3; border: 1px solid #abefc6; color: #067647; padding: 8px 12px; border-radius: 8px; font-size: 13px; }
.tab-bar { display: flex; gap: 4px; border-bottom: 1px solid var(--border); margin-bottom: 14px; }
.tab-btn { border: none; background: none; padding: 8px 16px; font-size: 14px; cursor: pointer; color: var(--muted); border-bottom: 2px solid transparent; margin-bottom: -1px; }
.tab-btn.active { color: var(--brand); border-bottom-color: var(--brand); font-weight: 700; }
.panel-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 14px; }
.panel-card h3, .detail-panel h3 { margin: 0 0 10px; font-size: 15px; }
.form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; align-items: end; }
.form-grid label, .review-form label, .inline-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.form-grid input, .form-grid select, .inline-form input, .inline-form select, .review-form input, .review-form select, .note-input { border: 1px solid var(--border); border-radius: 6px; padding: 7px 9px; font-size: 13px; box-sizing: border-box; width: 100%; }
.form-actions { display: flex; align-items: center; gap: 10px; grid-column: 1 / -1; }
.hint { font-size: 12px; color: var(--muted); }
.detail-panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin: 16px 0; }
.detail-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; }
.detail-head h3 { margin: 0; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.head-actions { display: flex; gap: 8px; }
.accept-code { background: #eef4ff; color: #1d4ed8; padding: 2px 8px; border-radius: 5px; font-size: 13px; }
.data-table.compact th, .data-table.compact td { padding: 6px 8px; font-size: 12px; }
.orig-reading { color: #b42318; font-size: 14px; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
.warn-text { color: #b54708; font-size: 13px; }
.ok-text { color: #067647; font-size: 13px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; white-space: nowrap; }
.badge.status-ok { background: #ecfdf3; color: #067647; }
.badge.status-warn { background: #fffaeb; color: #b54708; }
.badge.status-danger { background: #fef3f2; color: #b42318; }
.badge.status-info { background: #eff6ff; color: #1d4ed8; }
.excluded-list, .supplement-list { list-style: none; padding: 0; margin: 8px 0; display: flex; flex-direction: column; gap: 6px; }
.excluded-item { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: #fff7ed; border: 1px solid #fed7aa; border-radius: 6px; padding: 6px 10px; font-size: 13px; }
.detail-actions, .verify-row { display: flex; gap: 10px; align-items: center; margin-top: 12px; flex-wrap: wrap; }
.note-input { max-width: 320px; }
.row-changed { background: #fff1f2; }
.case-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
@media (max-width: 1100px) { .case-grid { grid-template-columns: 1fr; } }
.case-col h4 { font-size: 14px; margin: 14px 0 8px; }
.app-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; background: #fbfdff; }
.app-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.election-card { border: 1px dashed #f0a988; background: #fff7ed; border-radius: 8px; padding: 12px; margin: 10px 0; }
.inline-form { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; margin: 10px 0; padding: 10px; background: #f8fafc; border-radius: 8px; }
.inline-form h5 { flex-basis: 100%; margin: 0 0 2px; font-size: 13px; }
.inline-form select, .inline-form input { width: auto; min-width: 160px; flex: 1; }
.correction-form { background: #fef2f2; }
.reviewer-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 6px; }
.reviewer-list li { display: flex; align-items: center; gap: 10px; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 13px; background: #fff; }
.reviewer-list li.reviewed { background: #f0fdf4; }
.reviewer-name { font-weight: 600; min-width: 70px; }
.review-form { display: flex; flex-direction: column; gap: 8px; margin: 12px 0; }
.check-line { flex-direction: row !important; align-items: center; gap: 6px; }
.receipt-card { border: 1px solid #abefc6; background: #f6fef9; border-radius: 8px; padding: 12px; margin: 10px 0; }
.new-conclusion-box { border-top: 1px dashed #abefc6; margin-top: 10px; padding-top: 10px; }
.conflict-box { background: #fffbeb; border: 1px solid #fde68a; border-radius: 8px; padding: 10px 12px; margin: 10px 0; }
.conflict-box h4 { margin: 0 0 6px; font-size: 13px; color: #92400e; }
.conflict-item { display: flex; gap: 8px; align-items: flex-start; font-size: 12px; padding: 4px 0; flex-wrap: wrap; }
.event-timeline { list-style: none; padding: 0; margin: 0; max-height: 260px; overflow-y: auto; font-size: 12px; }
.event-timeline li { display: flex; gap: 8px; padding: 3px 0; border-bottom: 1px solid #f0f2f5; }
.event-time { color: var(--muted); font-family: monospace; }
.event-kind { font-weight: 600; color: #1d4ed8; min-width: 170px; }
.elig-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 16px; }
@media (max-width: 900px) { .elig-grid { grid-template-columns: 1fr; } }
.elig-col { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px; }
.report-card { border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; border: 1px solid var(--border); }
.report-card.issued { background: #f6fef9; border-color: #abefc6; }
.report-card.draft { background: #fffaeb; border-color: #fde68a; }
.verify-tool .inline-form { background: #fff; padding: 0; }
.verify-result { background: #1e293b; color: #e2e8f0; border-radius: 6px; padding: 10px; font-size: 12px; max-height: 260px; overflow: auto; white-space: pre-wrap; }
</style>

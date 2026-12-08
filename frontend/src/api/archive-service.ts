/** 发布存档与补发复核子系统的前端接口封装。 */
import { request } from './client'

export interface ArchiveState {
  archive_query_mode: 'normal' | 'recovering' | 'down'
  archive_query_mode_label: string
  query_available: boolean
  counts: Record<string, number>
  server_time: string
}

export interface Bridge {
  bridge_code: string
  bridge_name: string
  bridge_no?: string
  structure?: string
  region?: string
  status?: string
  note?: string
}

export interface EvidenceReading {
  evidence_no: string
  evidence_name?: string
  archived_reading?: string | null
  archived_temperature_c?: number | null
  live_reading?: string | null
  live_temperature_c?: number | null
  temperature_changed?: boolean
  verification_status?: string
  recorded_by?: string
}

export interface Evidence extends EvidenceReading {
  kind: string
  location?: string
  recorded_at?: string
  status: string
  current_reading_text?: string
  corrections?: Array<{
    from_reading?: string
    to_reading?: string
    actor?: string
    reason?: string
    verified: boolean
    verifier?: string
    created_at: string
  }>
}

export interface ArchiveItem {
  id: number
  archive_no: string
  accept_no: string
  release_key: string
  bridge_code: string
  pred_no: string
  pred_version: string
  actor?: string
  status: string
  delivery_status: string
  created_at: string
  replayed?: boolean
  replay_reason?: string
  query_status?: string
  query_degraded?: boolean
  query_warning?: string
  evidence_snapshot: Array<Record<string, unknown>>
  excluded: Array<Record<string, unknown>>
  pending_item?: PendingItem | null
  cases?: Array<Record<string, unknown>>
  bridge?: Bridge
}

export interface PendingItem {
  id: number
  item_no: string
  archive_no: string
  bridge_code: string
  title: string
  status: string
  approver?: string | null
  reviewed_at?: string | null
  review_note?: string | null
  evidence_nos: string[]
  created_at: string
  readings: EvidenceReading[]
}

export interface Application {
  app_no: string
  case_no: string
  app_type: 'continue_original_temperature' | 'new_evidence' | string
  election?: string | null
  evidence_no?: string | null
  temperature_c?: number | null
  reading_text?: string | null
  verified: boolean
  submitted_by: string
  submitted_at: string
  status: string
  note?: string | null
  payload?: Record<string, unknown>
}

export interface Reviewer {
  user_id: string
  name: string
  role: string
  has_reviewed?: boolean
  can_review?: boolean
  scope_bridge?: string
}

export interface ReviewRecord {
  record_no: string
  reviewer_id: string
  reviewer_name?: string
  reviewer_role?: string
  action: string
  decision?: string
  usable_for_new_conclusion?: boolean | null
  detail?: Record<string, unknown>
  receipt_no?: string | null
  created_at: string
}

export interface Receipt {
  receipt_no: string
  case_no: string
  accept_no: string
  supplement_no?: string | null
  report_no?: string | null
  verify_code: string
  payload: Record<string, any>
  created_at: string
  valid: boolean
}

export interface ReconfirmEntry {
  entry_no: string
  token: string
  reconfirm_path: string
  case_no: string
  conclusion_report_no: string
  status: string
  created_by?: string
  created_at: string
  confirmed_by?: string | null
  confirmed_at?: string | null
  note?: string | null
  trace: Array<Record<string, unknown>>
}

export interface Conflict {
  type: string
  severity?: string
  message?: string
  evidence_no?: string
  archive_value?: string
  live_value?: string
  [key: string]: unknown
}

export interface CaseItem {
  id: number
  case_no: string
  accept_no: string
  kind: 'reissue_21' | 'new_18' | string
  kind_label?: string
  archive_no?: string | null
  bridge_code: string
  original_report_no?: string | null
  status: string
  initiator: string
  election?: string | null
  created_at: string
  updated_at: string
  reviewer_panel: Reviewer[]
  reviewer_user_ids: string[]
  reviewers: Reviewer[]
  remaining_reviewers: Reviewer[]
  applications: Application[]
  review_records: ReviewRecord[]
  receipt?: Receipt | null
  reconfirmation?: ReconfirmEntry | null
  conflicts: Conflict[]
  events: Array<Record<string, unknown>>
}

export interface ReportItem {
  id: number
  report_no: string
  bridge_code: string
  report_kind: string
  version_label?: string
  status: string
  temperature_basis?: string
  conclusion?: string
  author?: string
  signer?: string
  issued_at?: string | null
  supersedes_report_no?: string
  supplements: Array<Record<string, unknown>>
}

async function jsonOrThrow<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const text = await response.text()
  const data = text ? JSON.parse(text) : {}
  if (!response.ok) {
    const detail = data?.detail
    const message =
      (detail && typeof detail === 'object' && detail.message) ||
      (typeof detail === 'string' ? detail : null) ||
      `接口返回 ${response.status}`
    const error = new Error(message) as Error & { code?: string; status?: number; details?: unknown }
    error.code = detail && typeof detail === 'object' ? detail.code : undefined
    error.status = response.status
    error.details = detail && typeof detail === 'object' ? detail.details : undefined
    throw error
  }
  return data as T
}

function post<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return jsonOrThrow<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export const archiveApi = {
  overview: () => jsonOrThrow<{ ok: boolean; state: ArchiveState }>('/api/archive/overview'),
  resetScenario: () => post<{ ok: boolean; state: ArchiveState }>('/api/archive/scenario/reset', {}),
  setQueryMode: (mode: string) =>
    post<{ ok: boolean; state: ArchiveState }>('/api/archive/system/query-mode', { mode }),
  bridges: () => jsonOrThrow<{ ok: boolean; items: Bridge[] }>('/api/archive/bridges'),
  predictions: (bridge?: string) =>
    jsonOrThrow<{ ok: boolean; items: Array<Record<string, any>> }>(
      `/api/archive/predictions${bridge ? `?bridge=${encodeURIComponent(bridge)}` : ''}`,
    ),
  evidence: (bridge?: string) =>
    jsonOrThrow<{ ok: boolean; items: Evidence[] }>(
      `/api/archive/evidence${bridge ? `?bridge=${encodeURIComponent(bridge)}` : ''}`,
    ),
  createArchive: (body: Record<string, unknown>) =>
    post<{ ok: boolean; replayed: boolean; archive: ArchiveItem }>('/api/archive/archives', body),
  archives: () => jsonOrThrow<{ ok: boolean; items: ArchiveItem[] }>('/api/archive/archives'),
  archive: (no: string) =>
    jsonOrThrow<{ ok: boolean; item: ArchiveItem }>(`/api/archive/archives/${encodeURIComponent(no)}`),
  pending: () => jsonOrThrow<{ ok: boolean; items: PendingItem[] }>('/api/archive/pending'),
  pendingItem: (no: string) =>
    jsonOrThrow<{ ok: boolean; item: PendingItem }>(`/api/archive/pending/${encodeURIComponent(no)}`),
  verifyPending: (no: string, actor: string, decision: 'pass' | 'fail', note?: string) =>
    post<{ ok: boolean; item: PendingItem }>(`/api/archive/pending/${encodeURIComponent(no)}/verify`,
      { actor, decision, note }),
  eligibility: (bridge: string) =>
    jsonOrThrow<{ ok: boolean; eligibility: Record<string, any> }>(
      `/api/archive/eligibility?bridge=${encodeURIComponent(bridge)}`),
  reports: () => jsonOrThrow<{ ok: boolean; items: ReportItem[] }>('/api/archive/reports'),
  startCase: (body: Record<string, unknown>) =>
    post<{ ok: boolean; replayed: boolean; case: CaseItem }>('/api/archive/cases', body),
  cases: () => jsonOrThrow<{ ok: boolean; items: CaseItem[] }>('/api/archive/cases'),
  caseDetail: (no: string) =>
    jsonOrThrow<{ ok: boolean; item: CaseItem }>(`/api/archive/cases/${encodeURIComponent(no)}`),
  reviewers: (no: string) =>
    jsonOrThrow<{ ok: boolean; item: { eligible_reviewers: Reviewer[]; remaining_reviewers: Reviewer[] } }>(
      `/api/archive/cases/${encodeURIComponent(no)}/reviewers`),
  submitApplication: (no: string, body: Record<string, unknown>) =>
    post<{ ok: boolean; application: Application; case: CaseItem }>(
      `/api/archive/cases/${encodeURIComponent(no)}/applications`, body),
  reviewCase: (no: string, body: Record<string, unknown>) =>
    post<Record<string, any>>(`/api/archive/cases/${encodeURIComponent(no)}/review`, body),
  reviewByAcceptance: (acceptNo: string, body: Record<string, unknown>) =>
    post<Record<string, any>>(`/api/archive/acceptances/${encodeURIComponent(acceptNo)}/review`, body),
  verifyAcceptance: (no: string) =>
    jsonOrThrow<{ ok: boolean; item: Record<string, unknown> }>(
      `/api/archive/acceptances/${encodeURIComponent(no)}/verify`),
  verifyReceipt: (no: string) =>
    jsonOrThrow<{ ok: boolean; verified: boolean; receipt: Receipt }>(
      `/api/archive/receipts/${encodeURIComponent(no)}/verify`),
  getReconfirm: (token: string) =>
    jsonOrThrow<{ ok: boolean; item: ReconfirmEntry }>(`/api/archive/reconfirm/${encodeURIComponent(token)}`),
  confirmReconfirm: (token: string, actor: string, note?: string) =>
    post<{ ok: boolean; reconfirmation: ReconfirmEntry; conclusion_report: Record<string, unknown> }>(
      `/api/archive/reconfirm/${encodeURIComponent(token)}/confirm`, { actor, note }),
  correctEvidence: (no: string, body: Record<string, unknown>) =>
    post<{ ok: boolean; item: Evidence }>(`/api/archive/evidence/${encodeURIComponent(no)}/correct`, body),
}

// Typed client for the ChequeCheck V2 FastAPI backend (api/main.py).
// Every type here mirrors a real response shape; nothing is invented client-side.
// The JWT lives in sessionStorage and is sent as a Bearer header. The backend enforces every permission —
// the `can` helpers below only decide what the UI *offers*, never what is allowed.

export type Role = "uploader" | "reviewer" | "checker" | "bank_admin" | "auditor";
export type FieldState = "confident" | "uncertain" | "not_detected" | "unsupported";
export type Outcome = "pass" | "fail_verified" | "fail_unverified" | "not_checked" | "not_applicable";
export type DecisionOutcome = "APPROVED" | "NEEDS_REVIEW" | "REJECTED" | "ON_HOLD" | "RECAPTURE";

/** user_id / full_name / kind come from the server at login (Phase 8); older stored sessions may lack them. */
export interface Session { token: string; role: Role; username: string; user_id?: string; full_name?: string | null; kind?: string }
export interface Candidate {
  text: string; score: number | null; parsed?: unknown; parse_error?: string | null;
  /** meta.source names the reading path (readers 1.3): unconstrained, words:clean+vocab_constrained, figures:digits_only, ... */
  meta?: { source?: string; [k: string]: unknown };
}
export interface FieldResult {
  state: FieldState; value: unknown; raw_text: string | null; confidence: number | null; calibration: string;
  box: number[] | null; source: string | null; reasons: string[]; candidates: Candidate[]; model_ids: string[];
  provenance?: Record<string, unknown>[]; evidence?: Record<string, unknown>[];
}
export interface Check {
  rule_id: string; outcome: Outcome; requirement: "required" | "optional"; hard: boolean; reason: string;
  details: Record<string, unknown>;
  /** Phase 7: format scope and why the rule ran for this cheque; field values it used. */
  scope?: "universal" | "cts2010" | "idrbt"; applicability?: string;
  inputs?: Record<string, { state: string; value: unknown; raw_text: string | null; confidence: number | null; source: string | null }>;
}
export interface Decision {
  outcome: DecisionOutcome | string; step: number; deciding_rule: string; reasons: string[]; return_reasons: string[];
  release_date: string | null; versions: Record<string, string | null>;
}
export interface ReviewState {
  review_run: number | null; proposed_outcome: string | null; checker_required: boolean | null;
  final_outcome: string | null; final_by: string | null; final_at: string | null;
  /** Phase 8: run reviewers work from (set by a manual format override). */
  base_run?: number | null;
  /** Phase 8: server-computed - a human review is still owed (a manual format override never releases a cheque by itself). */
  awaiting_review?: boolean;
}
/** Identity as recorded at the time (Phase 8). `name`/`role` are null when they were never recorded. */
export interface ActorRef {
  user_id: string | null; username: string; name: string | null; role: Role | string | null;
  attribution: "individual" | "shared_role" | "system" | "not_recorded"; note: string | null;
}
export interface UploaderRef { user_id?: string | null; username: string; full_name?: string | null; role?: string | null; kind?: string; attribution?: string }
export interface UserProfile {
  user_id: string; username: string; full_name: string | null; email: string | null; role: Role; status: "active" | "disabled";
  kind: "individual" | "shared_role"; created_at: string | null; created_by_id: string | null; updated_at: string | null;
  last_login_at: string | null; event_count?: number; last_activity_at?: string | null; permissions?: string[];
}
export interface ActivityEvent {
  id: number; event_id: string | null; at: string; action: string; action_label: string; entity: string; entity_type: string;
  entity_id: string; cheque_id: string | null; actor: ActorRef; before: Record<string, unknown> | null;
  after: Record<string, unknown> | null; details?: Record<string, unknown>;
}
export interface LifecycleStage {
  stage: string; at: string; action: string; event_id: string | null; audit_row: number; actor: ActorRef;
  [k: string]: unknown;
}
export interface Lifecycle {
  cheque_id: string; current_stage: string; final_outcome: string | null; stages: LifecycleStage[];
  uploaded_by: UploaderRef | null; note: string | null;
}
export interface ChequeResult {
  id: string; mode: "presenting" | "paying"; stage: string; created_at: string; run: number;
  image: { sha256: string; width: number; height: number };
  quality: Record<string, unknown> | null;
  fields: Record<string, FieldResult>; checks: Check[]; decision: Decision | null;
  risk: { band: "low" | "medium" | "high" | string; reasons: string[]; calibrated?: boolean } | null;
  failed: boolean; review: ReviewState; runs: number[];
  /** Phase 3: layout format with its evidence; null for cheques processed before format identification existed. */
  format?: FormatInfo | null;
  format_requested?: string | null;
  uploaded_by?: UploaderRef | null;
}
export interface FormatInfo {
  format: "cts2010_synthetic" | "idrbt" | "unknown";
  status: "identified" | "unknown" | "manual" | "unavailable";
  layout: string | null; similarity: number | null; margin: number | null;
  thresholds: { min_similarity?: number; min_margin?: number };
  selection: "automatic" | "manual"; automatic_prediction: Omit<FormatInfo, "automatic_prediction"> | null;
  method: string; index_version: string | null; leaf_locator: string | null;
  top: { layout: string; similarity: number }[]; reasons: string[];
}
export interface ChequeListItem { id: string; created_at: string; mode: string; stage: string; final_outcome: string | null; format?: string | null; uploaded_by?: UploaderRef | null }
export interface ReviewQueueItem {
  id: string; created_at: string; mode: string; stage: string; amount_paise: number | null; deciding_rule: string; reasons: string[];
}
export interface CheckerQueueItem {
  id: string; created_at: string; mode: string; proposed_outcome: string; proposed_by: string | null;
  amount_paise: number | null; proposal: ProposalPayload;
}
export interface ProposalPayload {
  run?: number; corrections?: Record<string, { value: unknown; reason: string }>; proposed_outcome?: string; reason?: string;
  system_decision_original?: string; system_decision_after_corrections?: string; checker_required?: boolean;
}
export interface ReviewEntry { at: string; by: string; action: string; notes: string; payload: Record<string, unknown> }
export interface HealthResponse {
  status: string; components: Record<string, { ready: boolean; detail?: string | null }>;
  audit_chain: { ok: boolean; detail: string }; degraded: string[];
  /** Phase 10: where data lives and whether it survives a restart (declared by the deployment). */
  storage?: { data_dir_configured: boolean; persistent: boolean | null; note: string; writable: boolean };
}
export interface ChequeAudit {
  chain: { ok: boolean; detail: string; first_bad_row: number | null };
  events: { id: number; at: string; actor: string; action: string; payload: unknown; hash: string; prev_hash: string;
    event_id?: string | null; actor_detail?: ActorRef; before?: unknown; after?: unknown }[];
}
export interface AuditRow { id: number; at: string; actor: string; action: string; entity: string; hash: string; actor_detail?: ActorRef }
export interface ReplayResponse {
  cheque_id: string; run: number; note: string;
  version_changes: Record<string, { before: unknown; after: unknown }>;
  decision: { before: string | null; after: string | null };
  fields_changed: Record<string, { before: Record<string, unknown>; after: Record<string, unknown> }>;
  checks_changed: Record<string, { before: string | null; after: string | null }>;
}
export interface ReviewSubmitResponse {
  stage: string; run: number; checker_required: boolean; final_outcome: string | null; system_decision_after_corrections: string;
}

/* ── Session ─────────────────────────────────────────────────────── */
const KEY = "chequecheck.session";
export const SESSION_EXPIRED_EVENT = "chequecheck:session-expired";

function jwtExp(token: string): number | null {
  try {
    const part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const claims = JSON.parse(atob(part)) as { exp?: number };
    return typeof claims.exp === "number" ? claims.exp * 1000 : null;
  } catch { return null; }
}

export const session = {
  get(): Session | null {
    try {
      const raw = sessionStorage.getItem(KEY);
      if (!raw) return null;
      const s = JSON.parse(raw) as Session;
      const exp = jwtExp(s.token);
      if (exp !== null && exp <= Date.now()) { sessionStorage.removeItem(KEY); return null; }
      return s;
    } catch { return null; }
  },
  set(s: Session) { try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode: session lasts for this tab only */ } },
  clear() { try { sessionStorage.removeItem(KEY); } catch { /* noop */ } },
  /** Token expiry (epoch ms) read from the JWT `exp` claim, for display only. */
  expiresAt(): number | null { const s = session.get(); return s ? jwtExp(s.token) : null; },
};

export class ApiError extends Error {
  constructor(public status: number, msg: string) { super(msg); }
}

/** Turns backend status codes into messages a bank operator can act on. */
function friendly(status: number, detail: string): string {
  if (status === 401) return "Your session has ended. Please sign in again.";
  if (status === 403) return "Your role is not permitted to do this.";
  if (status === 404) return "That record could not be found.";
  if (status === 413) return detail || "The file is too large.";
  if (status === 429) return "Too many uploads in a short time — wait a moment and try again.";
  // The API runs on a Hugging Face Space that sleeps when idle: the proxy answers 502/503/504 while it starts.
  if (status === 502 || status === 503 || status === 504) return "The ChequeCheck server is starting up or temporarily unavailable (it may be waking from sleep). Try again in a minute.";
  if (status >= 500) return detail && detail !== "internal error" ? `Server error: ${detail}` : "The server could not complete the request. Try again shortly.";
  return detail ? detail.charAt(0).toUpperCase() + detail.slice(1) : "The request was not accepted.";
}

async function request<T>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const s = session.get();
  const headers = new Headers(init.headers);
  if (s) headers.set("Authorization", `Bearer ${s.token}`);
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the ChequeCheck server. Check that the API is running.");
  }
  if (res.status === 401 && s) {
    session.clear();
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  if (!res.ok) {
    let detail = "";
    try { const j = await res.json(); detail = typeof j.detail === "string" ? j.detail : ""; } catch { /* non-JSON body */ }
    throw new ApiError(res.status, friendly(res.status, detail));
  }
  return (raw ? res.blob() : res.json()) as Promise<T>;
}

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  login: (username: string, password: string) => request<Session>("/auth/login", post({ username, password })),
  health: () => request<HealthResponse>("/health"),
  upload: (file: File, mode: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    return request<{ id: string; status: string; events_token: string }>("/cheques", { method: "POST", body: fd });
  },
  eventsToken: () => request<{ token: string }>("/auth/events-token", { method: "POST" }),
  cheque: (id: string, run = 0) => request<ChequeResult>(`/cheques/${encodeURIComponent(id)}?run=${run}`),
  list: (limit = 200) => request<ChequeListItem[]>(`/cheques?limit=${limit}`),
  image: (id: string) => request<Blob>(`/cheques/${encodeURIComponent(id)}/image`, {}, true),
  report: (id: string) => request<Blob>(`/cheques/${encodeURIComponent(id)}/report.pdf`, {}, true),
  replay: (id: string) => request<ReplayResponse>(`/cheques/${encodeURIComponent(id)}/replay`, { method: "POST" }),
  reviewQueue: () => request<ReviewQueueItem[]>("/review-queue"),
  checkerQueue: () => request<CheckerQueueItem[]>("/checker-queue"),
  submitReview: (id: string, body: { corrections: { field: string; value: string; reason: string }[]; proposed_outcome: string; reason: string }) =>
    request<ReviewSubmitResponse>(`/cheques/${encodeURIComponent(id)}/review`, post(body)),
  check: (id: string, action: "approve" | "reject", reason: string) =>
    request<{ stage: string; final_outcome: string | null }>(`/cheques/${encodeURIComponent(id)}/check`, post({ action, reason })),
  history: (id: string) => request<ReviewEntry[]>(`/cheques/${encodeURIComponent(id)}/review-history`),
  audit: (id: string) => request<ChequeAudit>(`/cheques/${encodeURIComponent(id)}/audit`),
  auditLog: (limit = 500) => request<AuditRow[]>(`/audit?limit=${limit}`),
  // Phase 8: identity, users, activity. The server takes the actor from the token - never from these bodies.
  me: () => request<UserProfile>("/me"),
  myActivity: (limit = 200) => request<ActivityEvent[]>(`/me/activity?limit=${limit}`),
  changeMyPassword: (current_password: string, new_password: string) => request<{ status: string }>("/me/password", post({ current_password, new_password })),
  users: () => request<UserProfile[]>("/users"),
  userActivity: (id: string, limit = 500) => request<{ user: UserProfile; events: ActivityEvent[] }>(`/users/${encodeURIComponent(id)}/activity?limit=${limit}`),
  createUser: (body: { username: string; full_name: string; email: string | null; role: Role; password: string }) => request<UserProfile>("/users", post(body)),
  setUserRole: (id: string, role: Role, reason: string) => request<UserProfile>(`/users/${encodeURIComponent(id)}/role`, post({ role, reason })),
  setUserStatus: (id: string, status: "active" | "disabled", reason: string) => request<UserProfile>(`/users/${encodeURIComponent(id)}/status`, post({ status, reason })),
  resetUserPassword: (id: string, password: string, reason: string) => request<UserProfile>(`/users/${encodeURIComponent(id)}/password`, post({ password, reason })),
  activity: (q: { actor_id?: string; cheque_id?: string; action?: string; limit?: number } = {}) =>
    request<ActivityEvent[]>(`/activity?${new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)]))}`),
  chequeActivity: (id: string) => request<Lifecycle>(`/cheques/${encodeURIComponent(id)}/activity`),
  overrideFormat: (id: string, format: string, reason: string) =>
    request<{ run: number; decision: string; deciding_rule: string }>(`/cheques/${encodeURIComponent(id)}/format`, post({ format, reason })),
  startReview: (id: string) => request<{ stage: string }>(`/cheques/${encodeURIComponent(id)}/review/start`, { method: "POST" }),
  addRemark: (id: string, text: string) => request<{ event_id: string; at: string }>(`/cheques/${encodeURIComponent(id)}/remarks`, post({ text })),
};

/** A fresh key per selected file: every retry of THAT upload reuses it, so the server never creates a second cheque. */
export function newIdempotencyKey(): string {
  try { return crypto.randomUUID().replace(/-/g, ""); }
  catch { return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join(""); }
}

export type UploadResult = { id: string; status: string; events_token: string; duplicate?: boolean };
const RETRYABLE = new Set([0, 502, 503, 504]);  // network failure / cold start / gateway timeout
const UPLOAD_TIMEOUT_MS = 180_000;

function uploadOnce(file: File, mode: string, onProgress: (fraction: number) => void, format: string, key: string): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const s = session.get();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/cheques");
    xhr.timeout = UPLOAD_TIMEOUT_MS;
    if (s) xhr.setRequestHeader("Authorization", `Bearer ${s.token}`);
    xhr.setRequestHeader("Idempotency-Key", key);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError(0, "Cannot reach the ChequeCheck server. Check your connection; the server may also be starting up."));
    xhr.ontimeout = () => reject(new ApiError(504, friendly(504, "")));
    xhr.onload = () => {
      let body: { detail?: unknown } & Record<string, unknown> = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* non-JSON (e.g. a proxy error page) */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(body as unknown as UploadResult);
      if (xhr.status === 401 && s) { session.clear(); window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)); }
      reject(new ApiError(xhr.status, friendly(xhr.status, typeof body.detail === "string" ? body.detail : "")));
    };
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    fd.append("format", format);
    xhr.send(fd);
  });
}

/** POST /cheques via XHR (real byte progress). Retries ONLY network failures and 502/503/504 (a sleeping Space waking
 *  up), with the SAME Idempotency-Key, so a retry can never create a duplicate cheque or audit event. */
export async function uploadWithProgress(file: File, mode: string, onProgress: (fraction: number) => void, format: string = "auto",
  opts: { idempotencyKey?: string; onRetry?: (attempt: number, waitMs: number, reason: string) => void; delaysMs?: number[] } = {}): Promise<UploadResult> {
  const key = opts.idempotencyKey ?? newIdempotencyKey();
  const delays = opts.delaysMs ?? [3_000, 8_000, 15_000, 30_000];
  for (let attempt = 0; ; attempt++) {
    try {
      return await uploadOnce(file, mode, onProgress, format, key);
    } catch (e) {
      const status = e instanceof ApiError ? e.status : -1;
      if (!RETRYABLE.has(status) || attempt >= delays.length) throw e;
      opts.onRetry?.(attempt + 1, delays[attempt], (e as Error).message);
      onProgress(0);
      await new Promise((r) => setTimeout(r, delays[attempt]));
    }
  }
}

/** Mirrors core/auth.py PERMISSIONS — used only to decide what to show. The server re-checks every call. */
export const can = {
  upload: (r?: Role) => r === "uploader" || r === "bank_admin",
  review: (r?: Role) => r === "reviewer" || r === "bank_admin",
  check: (r?: Role) => r === "checker" || r === "bank_admin",
  audit: (r?: Role) => r === "auditor" || r === "bank_admin",
  admin: (r?: Role) => r === "bank_admin",
  usersRead: (r?: Role) => r === "bank_admin" || r === "auditor",
  usersAdmin: (r?: Role) => r === "bank_admin",
  formatOverride: (r?: Role) => r === "uploader" || r === "reviewer" || r === "bank_admin",
  remark: (r?: Role) => r === "reviewer" || r === "checker" || r === "bank_admin",
};

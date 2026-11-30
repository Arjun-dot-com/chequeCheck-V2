// Typed client for the ChequeCheck V2 FastAPI backend (api/main.py).
// Every type here mirrors a real response shape; nothing is invented client-side.
// The JWT lives in sessionStorage and is sent as a Bearer header. The backend enforces every permission —
// the `can` helpers below only decide what the UI *offers*, never what is allowed.

export type Role = "uploader" | "reviewer" | "checker" | "bank_admin" | "auditor";
export type FieldState = "confident" | "uncertain" | "not_detected" | "unsupported";
export type Outcome = "pass" | "fail_verified" | "fail_unverified" | "not_checked" | "not_applicable";
export type DecisionOutcome = "APPROVED" | "NEEDS_REVIEW" | "REJECTED" | "ON_HOLD" | "RECAPTURE";

export interface Session { token: string; role: Role; username: string }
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
}
export interface Decision {
  outcome: DecisionOutcome | string; step: number; deciding_rule: string; reasons: string[]; return_reasons: string[];
  release_date: string | null; versions: Record<string, string | null>;
}
export interface ReviewState {
  review_run: number | null; proposed_outcome: string | null; checker_required: boolean | null;
  final_outcome: string | null; final_by: string | null; final_at: string | null;
}
export interface ChequeResult {
  id: string; mode: "presenting" | "paying"; stage: string; created_at: string; run: number;
  image: { sha256: string; width: number; height: number };
  quality: Record<string, unknown> | null;
  fields: Record<string, FieldResult>; checks: Check[]; decision: Decision | null;
  risk: { band: "low" | "medium" | "high" | string; reasons: string[]; calibrated?: boolean } | null;
  failed: boolean; review: ReviewState; runs: number[];
}
export interface ChequeListItem { id: string; created_at: string; mode: string; stage: string; final_outcome: string | null }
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
}
export interface ChequeAudit {
  chain: { ok: boolean; detail: string; first_bad_row: number | null };
  events: { id: number; at: string; actor: string; action: string; payload: unknown; hash: string; prev_hash: string }[];
}
export interface AuditRow { id: number; at: string; actor: string; action: string; entity: string; hash: string }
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
};

/** POST /cheques via XHR so the UI can show real upload progress (bytes sent), which fetch cannot report. */
export function uploadWithProgress(file: File, mode: string, onProgress: (fraction: number) => void): Promise<{ id: string; status: string; events_token: string }> {
  return new Promise((resolve, reject) => {
    const s = session.get();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/cheques");
    if (s) xhr.setRequestHeader("Authorization", `Bearer ${s.token}`);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError(0, "Cannot reach the ChequeCheck server. Check that the API is running."));
    xhr.onload = () => {
      let body: { detail?: unknown } & Record<string, unknown> = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* non-JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(body as unknown as { id: string; status: string; events_token: string });
      if (xhr.status === 401 && s) { session.clear(); window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)); }
      reject(new ApiError(xhr.status, friendly(xhr.status, typeof body.detail === "string" ? body.detail : "")));
    };
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    xhr.send(fd);
  });
}

/** Mirrors core/auth.py PERMISSIONS — used only to decide what to show. The server re-checks every call. */
export const can = {
  upload: (r?: Role) => r === "uploader" || r === "bank_admin",
  review: (r?: Role) => r === "reviewer" || r === "bank_admin",
  check: (r?: Role) => r === "checker" || r === "bank_admin",
  audit: (r?: Role) => r === "auditor" || r === "bank_admin",
  admin: (r?: Role) => r === "bank_admin",
};

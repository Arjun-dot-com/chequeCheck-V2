// Minimal typed API client. The JWT lives in sessionStorage; every request sends it as a Bearer header.

export type Role = "uploader" | "reviewer" | "checker" | "bank_admin" | "auditor";
export type FieldState = "confident" | "uncertain" | "not_detected" | "unsupported";
export type Outcome = "pass" | "fail_verified" | "fail_unverified" | "not_checked" | "not_applicable";

export interface Session { token: string; role: Role; username: string }
export interface Candidate { text: string; score: number | null; parsed?: unknown; parse_error?: string | null }
export interface FieldResult {
  state: FieldState; value: unknown; raw_text: string | null; confidence: number | null; calibration: string;
  box: number[] | null; source: string | null; reasons: string[]; candidates: Candidate[]; model_ids: string[];
  provenance?: Record<string, unknown>[]; evidence?: Record<string, unknown>[];
}
export interface Check { rule_id: string; outcome: Outcome; requirement: "required" | "optional"; hard: boolean; reason: string; details: Record<string, unknown> }
export interface Decision { outcome: string; step: number; deciding_rule: string; reasons: string[]; return_reasons: string[]; release_date: string | null; versions: Record<string, string> }
export interface ChequeResult {
  id: string; mode: "presenting" | "paying"; stage: string; created_at: string; run: number;
  image: { sha256: string; width: number; height: number };
  fields: Record<string, FieldResult>; checks: Check[]; decision: Decision | null;
  risk: { band: string; reasons: string[]; calibrated: boolean } | null; failed: boolean;
  review: { review_run: number | null; proposed_outcome: string | null; checker_required: boolean | null; final_outcome: string | null; final_by: string | null; final_at: string | null };
  runs: number[];
}
export interface ReviewEntry { at: string; by: string; action: string; notes: string; payload: Record<string, unknown> }
export interface HealthResponse {
  status: string;
  components: Record<string, { ready: boolean; detail?: string }>;
  audit_chain: { ok: boolean; detail: string };
  degraded: string[];
}
export interface ReplayResponse {
  cheque_id: string;
  run: number;
  version_changes: Record<string, { before: unknown; after: unknown }>;
  note: string;
  decision: { before: string | null; after: string | null };
  fields_changed: Record<string, { before: Record<string, unknown>; after: Record<string, unknown> }>;
  checks_changed: Record<string, { before: string | null; after: string | null }>;
}

const KEY = "chequecheck.session";
export const session = {
  get(): Session | null {
    try {
      const s = sessionStorage.getItem(KEY);
      return s ? (JSON.parse(s) as Session) : null;
    } catch { return null; }
  },
  set(s: Session) {
    try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* noop */ }
  },
  clear() {
    try { sessionStorage.removeItem(KEY); } catch { /* noop */ }
  },
};

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

async function request<T>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const s = session.get();
  const headers = new Headers(init.headers);
  if (s) headers.set("Authorization", `Bearer ${s.token}`);
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && s) { session.clear(); location.hash = "#/login"; }
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = typeof j.detail === "string" ? j.detail : "request was not accepted"; } catch { /* keep status text */ }
    throw new ApiError(res.status, detail);
  }
  return (raw ? res.blob() : res.json()) as Promise<T>;
}

const json = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  login: (username: string, password: string) => request<Session>("/auth/login", json({ username, password })),
  health: () => request<HealthResponse>("/health"),
  upload: (file: File, mode: string) => {
    const fd = new FormData(); fd.append("file", file); fd.append("mode", mode);
    return request<{ id: string; events_token: string }>("/cheques", { method: "POST", body: fd });
  },
  eventsToken: () => request<{ token: string }>("/auth/events-token", { method: "POST" }),
  cheque: (id: string, run = 0) => request<ChequeResult>(`/cheques/${id}?run=${run}`),
  list: () => request<{ id: string; created_at: string; mode: string; stage: string; final_outcome: string | null }[]>("/cheques"),
  image: (id: string) => request<Blob>(`/cheques/${id}/image`, {}, true),
  report: (id: string) => request<Blob>(`/cheques/${id}/report.pdf`, {}, true),
  replay: (id: string) => request<ReplayResponse>(`/cheques/${id}/replay`, { method: "POST" }),
  reviewQueue: () => request<{ id: string; created_at: string; mode: string; amount_paise: number | null; deciding_rule: string; reasons: string[] }[]>("/review-queue"),
  checkerQueue: () => request<{ id: string; created_at: string; mode: string; proposed_outcome: string; proposed_by: string | null; amount_paise: number | null; proposal: Record<string, unknown> }[]>("/checker-queue"),
  submitReview: (id: string, body: { corrections: { field: string; value: string; reason: string }[]; proposed_outcome: string; reason: string }) =>
    request<{ stage: string; checker_required: boolean; final_outcome: string | null; system_decision_after_corrections: string }>(`/cheques/${id}/review`, json(body)),
  check: (id: string, action: "approve" | "reject", reason: string) => request<{ stage: string; final_outcome: string | null }>(`/cheques/${id}/check`, json({ action, reason })),
  history: (id: string) => request<ReviewEntry[]>(`/cheques/${id}/review-history`),
  audit: (id: string) => request<{ chain: { ok: boolean; detail: string; first_bad_row: number | null }; events: { id: number; at: string; actor: string; action: string; payload: unknown; hash: string }[] }>(`/cheques/${id}/audit`),
};

export const can = {
  upload: (r?: Role) => r === "uploader" || r === "bank_admin",
  review: (r?: Role) => r === "reviewer" || r === "bank_admin",
  check: (r?: Role) => r === "checker" || r === "bank_admin",
  audit: (r?: Role) => r === "auditor" || r === "bank_admin",
  admin: (r?: Role) => r === "bank_admin",
};

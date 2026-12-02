// Display helpers and ALL user-facing wording in one place.
// Wording rules: never "fraud detected" / "verified authentic"; prefer "flagged for review",
// "signature similarity below threshold", "optical MICR read". `not_checked` is never shown as a pass.
import type { ChequeListItem, ChequeResult, FieldState, Outcome, Role } from "./api";

/* ── Money ───────────────────────────────────────────────────────── */
export function rupees(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "—";
  const r = Math.trunc(paise / 100), p = paise % 100; // integer arithmetic only
  const s = String(r);
  const last3 = s.slice(-3), rest = s.slice(0, -3);
  const grouped = rest ? rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + last3 : last3;
  return `₹${grouped}.${String(p).padStart(2, "0")}`;
}

/** "1,25,000.5" -> "12500050" (paise as a string) using string/BigInt math only; null if invalid. */
export function rupeesToPaise(input: string): string | null {
  const t = input.replace(/[,\s₹]/g, "");
  const m = /^(\d{1,10})(?:\.(\d{1,2}))?$/.exec(t);
  if (!m) return null;
  const paise = BigInt(m[1]) * 100n + BigInt((m[2] ?? "0").padEnd(2, "0"));
  return paise > 0n ? paise.toString() : null;
}

/** Mask every run of 9+ digits except its last 4 (account numbers). */
export function maskAccount(s: string): string {
  return s.replace(/\d{5,}(?=\d{4}(?!\d))/g, (m) => "•".repeat(m.length));
}

/* ── Dates ───────────────────────────────────────────────────────── */
export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
}
export function dateOnly(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}
export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "—";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return iso;
  const m = Math.round(ms / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return d < 30 ? `${d} d ago` : dateOnly(iso);
}
export function isToday(iso: string | null | undefined): boolean {
  if (!iso) return false;
  const d = new Date(iso), n = new Date();
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
}

export const shortId = (id: string) => id.slice(0, 8).toUpperCase();

/* ── Roles ───────────────────────────────────────────────────────── */
// "Receiver" is the user-facing name for the backend `reviewer` (maker) role. Permissions are unchanged.
export const ROLE_LABEL: Record<Role, string> = {
  uploader: "Uploader", reviewer: "Receiver", checker: "Checker", bank_admin: "Bank Admin", auditor: "Auditor",
};
export const ROLE_BLURB: Record<Role, string> = {
  uploader: "Submit cheques and track their validation progress.",
  reviewer: "Examine flagged cheques, correct readings and propose decisions.",
  checker: "Independently verify decisions proposed by receivers.",
  bank_admin: "Oversee operations, account checks and system health.",
  auditor: "Examine decisions, provenance and the tamper-evident audit trail (read-only).",
};

/* ── Fields ──────────────────────────────────────────────────────── */
export const FIELD_LABEL: Record<string, string> = {
  payee: "Payee", amount_words: "Amount in words", amount_figures: "Amount in figures", date: "Date",
  account_number: "Account number", ifsc: "IFSC", bank_block: "Bank & branch", micr_line: "MICR line",
  signature: "Signature region", cheque_number: "Cheque number",
};
export const FIELD_ORDER = ["amount_words", "amount_figures", "date", "payee", "account_number", "ifsc", "bank_block", "micr_line", "signature"];

export function fieldValue(field: string, v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if ((field === "amount_words" || field === "amount_figures") && typeof v === "number") return rupees(v);
  if (field === "micr_line" && typeof v === "object") {
    const m = v as Record<string, string>;
    const acct = m.account_short ? `••${String(m.account_short).slice(-4)}` : "?";
    return `Chq ${m.cheque_number ?? "?"} · MICR ${m.micr_code ?? "?"} · A/c ${acct} · TC ${m.txn_code ?? "?"}`;
  }
  if (typeof v === "object") return JSON.stringify(v);
  return field === "account_number" ? maskAccount(String(v)) : String(v);
}

export const STATE_LABEL: Record<FieldState, string> = {
  confident: "Confident", uncertain: "Uncertain", not_detected: "Not detected", unsupported: "Not read",
};
export const STATE_HELP: Record<FieldState, string> = {
  confident: "The model reading cleared its confidence threshold.",
  uncertain: "The model produced a reading but is not confident in it — a person should verify it.",
  not_detected: "The field region was not found on the image.",
  unsupported: "This field is located but not read by the current models.",
};

/* ── Check outcomes & rules ─────────────────────────────────────── */
export const OUTCOME_LABEL: Record<Outcome, string> = {
  pass: "Passed", fail_verified: "Failed (verified)", fail_unverified: "Flagged (unverified)",
  not_checked: "Not checked", not_applicable: "Not applicable",
};
export const OUTCOME_HELP: Record<Outcome, string> = {
  pass: "The check ran and its condition held.",
  fail_verified: "The check ran on confident inputs and failed.",
  fail_unverified: "The check failed, but its inputs were not confident — human verification required.",
  not_checked: "The check could not run (missing input or unavailable service). This is NOT a pass.",
  not_applicable: "The check does not apply to this processing mode.",
};

/** Names copied from validation/rules_catalogue.py, rephrased for operators. */
export const RULE_NAME: Record<string, string> = {
  "IQ-01": "Image quality (blur, glare, resolution, skew)",
  "EX-01": "Amount in words matches amount in figures",
  "EX-02": "Amount in words is readable (Indian grammar)",
  "EX-03": "Date is a valid calendar date",
  "EX-04": "IFSC format and master lookup",
  "EX-05": "MICR line structure (optical read)",
  "EX-06": "MICR bank code matches IFSC bank",
  "EX-07": "Required regions present",
  "RL-01": "Not stale (within validity period)",
  "RL-02": "Not post-dated",
  "RL-03": "Alteration / tampering indicators",
  "RL-04": "Bearer / crossing information",
  "AC-01": "Account exists and is active",
  "AC-02": "Cheque leaf issued to this account",
  "AC-03": "No stop-payment instruction",
  "AC-04": "Sufficient funds",
  "AC-05": "Positive Pay confirmation",
  "AC-06": "Not presented before (duplicate)",
  "SG-01": "Signature similarity to reference",
  "TM-02": "Behaviour vs account history",
  "FM-01": "Cheque format identified",
};
export const ruleName = (id: string) => RULE_NAME[id] ?? (id.startsWith("field:") ? `${FIELD_LABEL[id.slice(6)] ?? id.slice(6)} needs confirmation` : id === "risk:high" ? "High (uncalibrated) risk band" : id === "all-checks" ? "All required checks passed" : id);

export const CHECK_GROUPS: { key: string; name: string; match: (id: string) => boolean }[] = [
  { key: "iq", name: "Image quality", match: (id) => id.startsWith("IQ") },
  { key: "ex", name: "Extraction consistency", match: (id) => id.startsWith("EX") },
  { key: "rl", name: "Instrument rules", match: (id) => id.startsWith("RL") },
  { key: "ac", name: "Account checks", match: (id) => id.startsWith("AC") },
  { key: "sg", name: "Signature checks", match: (id) => id.startsWith("SG") },
  { key: "tm", name: "Tampering & behaviour", match: (id) => id.startsWith("TM") },
  { key: "fm", name: "Cheque format", match: (id) => id.startsWith("FM") },
];

/** Plain-language explanation of a check result, keeping the backend reason visible alongside. */
export function explainCheck(rule: string, outcome: Outcome): string | null {
  if (outcome === "not_checked") return "This check could not be performed, so it provides no assurance either way.";
  if (outcome === "not_applicable") return null;
  const failing = outcome === "fail_verified" || outcome === "fail_unverified";
  const human = outcome === "fail_unverified" ? " Human verification required." : "";
  const map: Record<string, string> = {
    "EX-01": "Amount in words and figures could not be confirmed as matching.",
    "IQ-01": "The image is not good enough to read reliably — a recapture is needed.",
    "RL-01": "The cheque appears to be older than its validity period.",
    "RL-02": "The cheque date appears to be in the future.",
    "AC-03": "A stop-payment instruction is recorded for this cheque leaf.",
    "AC-04": "Recorded balance may not cover the amount.",
    "AC-05": "Details do not match the Positive Pay registration.",
    "AC-06": "This cheque appears to have been presented before.",
    "FM-01": "The cheque's layout did not match a known format, or a manual choice contradicts the automatic result.",
    "SG-01": "Signature similarity to the reference specimen is below the acceptance threshold. Similarity is not proof of authenticity.",
  };
  return failing && map[rule] ? map[rule] + human : null;
}

/* ── Decisions & statuses ───────────────────────────────────────── */
export const DECISION_LABEL: Record<string, string> = {
  APPROVED: "Approved", NEEDS_REVIEW: "Needs review", REJECTED: "Rejected", ON_HOLD: "On hold", RECAPTURE: "Recapture requested",
};
export const DECISION_HELP: Record<string, string> = {
  APPROVED: "All required checks passed and every critical field was read confidently. This does not certify the cheque as authentic.",
  NEEDS_REVIEW: "The system could not decide safely on its own — a receiver must examine it.",
  REJECTED: "A hard rule failed on confirmed values.",
  ON_HOLD: "Verified post-dated: held until the release date.",
  RECAPTURE: "Image quality is insufficient. Capture the cheque again.",
};

/** Unified status a person sees for a cheque, derived from real backend state only. */
export type ChequeStatus =
  | "processing" | "failed" | "approved" | "needs_review" | "rejected" | "on_hold" | "recapture"
  | "awaiting_checker" | "returned" | "decided";

export const STATUS_META: Record<ChequeStatus, { label: string; tone: Tone; help: string }> = {
  processing: { label: "Processing", tone: "info", help: "The validation pipeline is running." },
  failed: { label: "Processing failed", tone: "danger", help: "The pipeline stopped with an error." },
  approved: { label: "Approved", tone: "success", help: DECISION_HELP.APPROVED },
  needs_review: { label: "Needs review", tone: "warning", help: DECISION_HELP.NEEDS_REVIEW },
  rejected: { label: "Rejected", tone: "danger", help: DECISION_HELP.REJECTED },
  on_hold: { label: "On hold", tone: "violet", help: DECISION_HELP.ON_HOLD },
  recapture: { label: "Recapture requested", tone: "neutral", help: DECISION_HELP.RECAPTURE },
  awaiting_checker: { label: "Awaiting checker", tone: "info", help: "A receiver proposed a decision; a checker must confirm it." },
  returned: { label: "Returned to receiver", tone: "warning", help: "A checker sent the proposal back for revision." },
  decided: { label: "Decided", tone: "neutral", help: "The system has decided; open the cheque for the outcome." },
};
export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "violet" | "accent";

const OUTCOME_TO_STATUS: Record<string, ChequeStatus> = {
  APPROVED: "approved", NEEDS_REVIEW: "needs_review", REJECTED: "rejected", ON_HOLD: "on_hold", RECAPTURE: "recapture",
};

/** Status from the list row alone (system decision unknown without the detail call → "decided"). */
export function statusFromList(r: Pick<ChequeListItem, "stage" | "final_outcome">, systemOutcome?: string | null): ChequeStatus {
  if (r.stage === "FAILED") return "failed";
  if (r.final_outcome) return OUTCOME_TO_STATUS[r.final_outcome] ?? "decided";
  if (r.stage === "REVIEWED") return "awaiting_checker";
  if (r.stage === "IN_REVIEW") return "returned";
  if (r.stage === "DECIDED" || r.stage === "CHECKED") return systemOutcome ? OUTCOME_TO_STATUS[systemOutcome] ?? "decided" : "decided";
  return "processing";
}
export function statusFromResult(r: ChequeResult): ChequeStatus {
  return statusFromList({ stage: r.stage, final_outcome: r.review.final_outcome }, r.decision?.outcome ?? null);
}

/* ── Pipeline ────────────────────────────────────────────────────── */
export const PIPELINE: { key: string; label: string; desc: string }[] = [
  { key: "RECEIVED", label: "Received", desc: "Image stored and format verified" },
  { key: "QUALITY_OK", label: "Quality check", desc: "Resolution, blur and glare screening" },
  { key: "PREPROCESSED", label: "Preprocessing", desc: "Deskew and normalisation" },
  { key: "DETECTED", label: "Field detection", desc: "Locate CTS-2010 field regions" },
  { key: "EXTRACTED", label: "Extraction", desc: "Read handwriting, print and optical MICR" },
  { key: "VALIDATED", label: "Validation", desc: "Instrument, account and signature checks" },
  { key: "DECIDED", label: "Decision", desc: "Decision with reasons and provenance" },
];
export const REVIEW_STAGES: { key: string; label: string; desc: string }[] = [
  { key: "IN_REVIEW", label: "Returned", desc: "Sent back to a receiver by a checker" },
  { key: "REVIEWED", label: "Reviewed", desc: "Receiver proposed a decision" },
  { key: "CHECKED", label: "Checked", desc: "Checker confirmed the proposal" },
];
export const TERMINAL_STAGES = ["DECIDED", "IN_REVIEW", "REVIEWED", "CHECKED", "FAILED"];

/* ── Review queue categories (derived from the real deciding rule + reasons) ─ */
export type ReviewCategory = "low_confidence" | "amount_mismatch" | "signature" | "positive_pay" | "not_checked" | "risk" | "other";
export const REVIEW_CATEGORY_LABEL: Record<ReviewCategory, string> = {
  low_confidence: "Low-confidence extraction",
  amount_mismatch: "Amount mismatch",
  signature: "Signature",
  positive_pay: "Positive Pay mismatch",
  not_checked: "Required check unavailable",
  risk: "High risk band",
  other: "Other validation failures",
};
export function reviewCategories(decidingRule: string, reasons: string[]): ReviewCategory[] {
  const out = new Set<ReviewCategory>();
  const all = [decidingRule, ...reasons].join(" | ");
  if (decidingRule.startsWith("field:") || /critical field \w+ is (uncertain|not_detected|unsupported)/.test(all)) out.add("low_confidence");
  if (/\bEX-01\b/.test(all)) out.add("amount_mismatch");
  if (/\bSG-01\b/.test(all)) out.add("signature");
  if (/\bAC-05\b/.test(all)) out.add("positive_pay");
  if (/required check not done/.test(all)) out.add("not_checked");
  if (decidingRule === "risk:high") out.add("risk");
  if (out.size === 0) out.add("other");
  return [...out];
}

/** Strips the "RULE: " prefix the decision engine puts on reasons, for readable display. */
export function cleanReason(reason: string): { rule: string | null; text: string } {
  const m = /^([A-Z]{2}-\d{2}|field:[a-z_]+|risk:\w+):\s*(.*)$/.exec(reason);
  return m ? { rule: m[1], text: m[2] } : { rule: null, text: reason };
}

export const CORRECTABLE = ["payee", "amount_words", "amount_figures", "date", "account_number", "ifsc", "cheque_number"] as const;

export const NOT_VERIFIED_NOTE =
  "Not verified by this system: magnetic MICR ink (optical read only), UV / watermark / paper security features, " +
  "legal or forensic fraud determination. Risk bands are uncalibrated.";

export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function titleCase(s: string) {
  return s.replace(/[_.]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/* ── Cheque formats (Phase 3) ────────────────────────────────────── */
export const FORMAT_LABEL: Record<string, string> = {
  cts2010_synthetic: "CTS-2010 (project layouts)", idrbt: "IDRBT real-bank leaf", unknown: "Unknown format",
};
export const FORMAT_STATUS_LABEL: Record<string, string> = {
  identified: "identified automatically", manual: "chosen manually", unknown: "not identified", unavailable: "identifier unavailable",
};

// Display helpers + ALL user-facing wording in one place.
// Wording rules: never "fraud detected" / "verified authentic"; prefer "flagged for review",
// "signature similarity below threshold", "optical MICR read".
import type { FieldState, Outcome } from "./api";

export function rupees(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "—";
  const r = Math.trunc(paise / 100), p = paise % 100; // integer arithmetic only
  const s = String(r);
  const last3 = s.slice(-3), rest = s.slice(0, -3);
  const grouped = rest ? rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + last3 : last3;
  return `₹${grouped}.${String(p).padStart(2, "0")}`;
}

/** "1,25,000.5" -> "12500050" (paise as a string) using string math only; null if invalid. */
export function rupeesToPaise(input: string): string | null {
  const t = input.replace(/[,\s₹]/g, "");
  const m = /^(\d{1,10})(?:\.(\d{1,2}))?$/.exec(t);
  if (!m) return null;
  const paise = BigInt(m[1]) * 100n + BigInt((m[2] ?? "0").padEnd(2, "0"));
  return paise > 0n ? paise.toString() : null;
}

/** Mask every run of 9+ digits except its last 4 (account numbers). */
export function maskAccount(s: string): string {
  return s.replace(/\d{5,}(?=\d{4}(?!\d))/g, (m) => "X".repeat(m.length));
}

export function fieldValue(field: string, v: unknown): string {
  if (v === null || v === undefined) return "—";
  if ((field === "amount_words" || field === "amount_figures") && typeof v === "number") return rupees(v);
  if (field === "micr_line" && typeof v === "object") {
    const m = v as Record<string, string>;
    const acct = m.account_short ? `XX${String(m.account_short).slice(-4)}` : "?";
    return `cheque ${m.cheque_number ?? "?"} · MICR ${m.micr_code ?? "?"} · a/c ${acct} · tc ${m.txn_code ?? "?"} (optical MICR read)`;
  }
  return field === "account_number" ? maskAccount(String(v)) : String(v);
}

export const FIELD_LABEL: Record<string, string> = {
  payee: "Payee", amount_words: "Amount (words)", amount_figures: "Amount (figures)", date: "Date",
  account_number: "Account number", ifsc: "IFSC", bank_block: "Bank / branch", micr_line: "MICR line", signature: "Signature region",
};

export const STATE_STYLE: Record<FieldState, { label: string; border: string; badge: string }> = {
  confident: { label: "confident", border: "border-emerald-500", badge: "bg-emerald-100 text-emerald-800" },
  uncertain: { label: "uncertain", border: "border-amber-500", badge: "bg-amber-100 text-amber-800" },
  not_detected: { label: "not detected", border: "border-rose-500", badge: "bg-rose-100 text-rose-800" },
  unsupported: { label: "not read", border: "border-slate-400", badge: "bg-slate-200 text-slate-700" },
};

export const OUTCOME_STYLE: Record<Outcome, { label: string; cls: string }> = {
  pass: { label: "pass", cls: "bg-emerald-100 text-emerald-800" },
  fail_verified: { label: "fail (verified)", cls: "bg-rose-100 text-rose-800" },
  fail_unverified: { label: "fail (unverified) — flagged for review", cls: "bg-amber-100 text-amber-800" },
  not_checked: { label: "not checked", cls: "bg-slate-200 text-slate-700" },
  not_applicable: { label: "not applicable", cls: "bg-slate-100 text-slate-500" },
};

export const DECISION_STYLE: Record<string, { title: string; cls: string }> = {
  APPROVED: { title: "Approved", cls: "bg-emerald-600" },
  NEEDS_REVIEW: { title: "Needs review — flagged for review", cls: "bg-amber-600" },
  REJECTED: { title: "Rejected", cls: "bg-rose-700" },
  ON_HOLD: { title: "On hold", cls: "bg-sky-700" },
  RECAPTURE: { title: "Recapture the image", cls: "bg-slate-700" },
};

export const CHECK_GROUPS: { name: string; match: (id: string) => boolean }[] = [
  { name: "Extraction", match: (id) => id.startsWith("IQ") || id.startsWith("EX") },
  { name: "Instrument", match: (id) => id.startsWith("RL") },
  { name: "Account", match: (id) => id.startsWith("AC") },
  { name: "Signature", match: (id) => id.startsWith("SG") },
  { name: "Behaviour", match: (id) => id.startsWith("TM") },
];

export const CORRECTABLE = ["payee", "amount_words", "amount_figures", "date", "account_number", "ifsc", "cheque_number"] as const;

export const NOT_VERIFIED_NOTE =
  "Not verified by this system: magnetic MICR ink (optical read only), UV / watermark / paper features, " +
  "legal or forensic fraud determination. Risk bands are uncalibrated.";

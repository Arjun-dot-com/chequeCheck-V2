"""Rule catalogue: one class per check. See config/rules.yaml for hard/optional sets and thresholds."""

from __future__ import annotations

import calendar
import datetime as dt
import re
import statistics

from .rules_base import CheckResult, Outcome, Requirement, RuleContext, Scope

COMPONENT_UNAVAILABLE = "component_unavailable"


def add_months(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return dt.date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


SCOPE_LABEL = {"universal": "universal (all cheque formats)", "cts2010": "CTS-2010 only", "idrbt": "IDRBT only"}


class Rule:
    id: str = ""
    name: str = ""
    account_rule: bool = False  # AC-*/SG-01/TM-02: not applicable when presenting
    scope: Scope = "universal"  # Phase 7: format family this rule is valid for

    def applies(self, ctx: RuleContext) -> bool:
        return not (self.account_rule and ctx.mode == "presenting")

    def format_gate(self, ctx: RuleContext) -> CheckResult | None:
        """None if the rule may run on this cheque's format, else the result to report instead."""
        if self.scope == "universal":
            return None
        fam = ctx.format_family()
        if fam in ("unknown", "unavailable"):
            # cannot tell whether a format-specific assumption holds: never treat as pass
            return self.not_checked(ctx, f"cheque format {fam}: {SCOPE_LABEL[self.scope]} rule cannot be selected")
        if fam != self.scope:
            return self._r(ctx, "not_applicable", f"{SCOPE_LABEL[self.scope]} rule; this cheque is {fam}")
        return None

    def applicability(self, ctx: RuleContext, outcome: str) -> str:
        fam = ctx.format_family()
        ev = ((ctx.cfg.get("rule_applicability") or {}).get(self.id) or {}).get(fam if self.scope == "universal" else self.scope)
        base = SCOPE_LABEL[self.scope]
        if outcome == "not_applicable":
            return f"{base}; not applicable to this cheque ({fam}, {ctx.mode} mode)"
        return f"{base}; cheque format {fam}" + (f"; verified: {ev}" if ev else "")

    def requirement(self, ctx: RuleContext) -> Requirement:
        return "optional" if self.id in ctx.cfg.get("optional_rules", []) else "required"

    def hard(self, ctx: RuleContext) -> bool:
        return self.id in ctx.cfg.get("hard_rules", [])

    # -- helpers
    def _r(self, ctx: RuleContext, outcome: Outcome, reason: str, depends_on: list[str] | None = None, **details: object) -> CheckResult:
        return CheckResult(rule_id=self.id, name=self.name, outcome=outcome, requirement=self.requirement(ctx),
                           hard=self.hard(ctx), reason=reason, depends_on=depends_on or [], details=details)

    def ok(self, ctx: RuleContext, reason: str, depends_on: list[str] | None = None, **d: object) -> CheckResult:
        return self._r(ctx, "pass", reason, depends_on, **d)

    def fail(self, ctx: RuleContext, reason: str, depends_on: list[str], **d: object) -> CheckResult:
        """fail_verified only if EVERY field the failure depends on is confident."""
        uncertain = [f for f in depends_on if ctx.f(f).state != "confident"]
        outcome: Outcome = "fail_unverified" if uncertain else "fail_verified"
        if uncertain:
            d["uncertain_inputs"] = uncertain
        return self._r(ctx, outcome, reason, depends_on, **d)

    def not_checked(self, ctx: RuleContext, reason: str, depends_on: list[str] | None = None, **d: object) -> CheckResult:
        return self._r(ctx, "not_checked", reason, depends_on, **d)

    def run(self, ctx: RuleContext) -> CheckResult:
        if not self.applies(ctx):
            res = self._r(ctx, "not_applicable", f"not applicable in {ctx.mode} mode")
        else:
            res = self.format_gate(ctx) or self.evaluate(ctx)
        res.scope = self.scope
        res.applicability = self.applicability(ctx, res.outcome)
        res.inputs = ctx.snapshot(res.depends_on)
        return res

    def evaluate(self, ctx: RuleContext) -> CheckResult:  # pragma: no cover - abstract
        raise NotImplementedError


# ------------------------------------------------------------------------------------------ IQ


class IQ01ImageQuality(Rule):
    id, name = "IQ-01", "image quality (blur, glare, resolution, skew)"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        q, c = ctx.quality, ctx.cfg["image_quality"]
        if q is None:
            return self.not_checked(ctx, f"{COMPONENT_UNAVAILABLE}: quality metrics not computed")
        problems = []
        if q.width_px < c["min_width_px"]:
            problems.append(f"resolution {q.width_px}px < {c['min_width_px']}px")
        if q.laplacian_var < c["min_laplacian_var"]:
            problems.append(f"blur: Laplacian variance {q.laplacian_var:.1f} < {c['min_laplacian_var']}")
        if q.glare_frac > c["max_glare_frac"]:
            problems.append(f"glare {q.glare_frac:.1%} > {c['max_glare_frac']:.0%}")
        if abs(q.skew_deg) > c["max_skew_deg"]:
            problems.append(f"skew {q.skew_deg:.1f} deg > {c['max_skew_deg']}")
        metrics = q.model_dump()
        if problems:
            return self._r(ctx, "fail_verified", "recapture needed: " + "; ".join(problems), metrics=metrics)
        return self.ok(ctx, "image quality acceptable", metrics=metrics)


# ------------------------------------------------------------------------------------------ EX


class EX01WordsEqualFigures(Rule):
    id, name = "EX-01", "amount in words equals amount in figures"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        w, f = ctx.f("amount_words"), ctx.f("amount_figures")
        deps = ["amount_words", "amount_figures"]
        if not (w.usable and f.usable):
            missing = [n for n, v in (("amount_words", w), ("amount_figures", f)) if not v.usable]
            return self.not_checked(ctx, f"no usable value for {missing}", deps)
        if w.value == f.value:
            return self.ok(ctx, f"words and figures agree ({f.value} paise)", deps, amount_paise=f.value)
        if ctx.cfg.get("ex01_mismatch_always_review", True):
            # Deliberate safety trade-off: a words/figures mismatch is never auto-rejected. Figures only become
            # confident by corroborating the words, so an automatic "verified mismatch" would rest on one read;
            # a human confirms both amounts and decides (a REJECTED proposal always needs a checker).
            return self._r(ctx, "fail_unverified", f"words {w.value} paise != figures {f.value} paise — mismatches always go to review",
                           deps, words_paise=w.value, figures_paise=f.value, return_reason="amount in words and figures differ",
                           policy="ex01_mismatch_always_review")
        return self.fail(ctx, f"words {w.value} paise != figures {f.value} paise", deps,
                         words_paise=w.value, figures_paise=f.value, return_reason="amount in words and figures differ")


class EX02WordsGrammar(Rule):
    id, name = "EX-02", "amount in words parses (Indian grammar)"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        w = ctx.f("amount_words")
        if w.state in ("not_detected", "unsupported") or w.raw_text is None:
            return self.not_checked(ctx, f"amount_words {w.state}", ["amount_words"])
        if w.value is None:
            return self.fail(ctx, f"words do not parse: {w.raw_text!r}", ["amount_words"])
        return self.ok(ctx, "words parse", ["amount_words"])


class EX03ValidDate(Rule):
    id, name = "EX-03", "valid calendar date"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        d = ctx.f("date")
        if d.state in ("not_detected", "unsupported") or d.raw_text is None:
            return self.not_checked(ctx, f"date {d.state}", ["date"])
        if d.value is None:
            return self.fail(ctx, f"no valid calendar date in {d.raw_text!r}", ["date"])
        return self.ok(ctx, f"date {d.value}", ["date"])


class EX04Ifsc(Rule):
    id, name = "EX-04", "IFSC format + master lookup"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        i = ctx.f("ifsc")
        if not i.usable:
            return self.not_checked(ctx, f"ifsc {i.state} / unreadable", ["ifsc"])
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", str(i.value)):
            return self.fail(ctx, f"IFSC {i.value} has invalid format", ["ifsc"])
        lookup = next((e for e in i.evidence if e.get("type") == "ifsc_lookup"), None)
        if lookup is None or lookup.get("outcome") == "not_checked":
            return self.not_checked(ctx, f"format valid; master lookup not done ({(lookup or {}).get('reason', 'no lookup')})", ["ifsc"])
        if lookup.get("outcome") == "pass":
            return self.ok(ctx, "IFSC valid and found in master", ["ifsc"])
        return self._r(ctx, "fail_unverified", "IFSC not found in master list", ["ifsc"], lookup=lookup)


class EX05MicrStructure(Rule):
    id, name = "EX-05", "MICR line structure (optical read)"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        m = ctx.f("micr_line")
        if m.state in ("not_detected", "unsupported"):
            return self.not_checked(ctx, f"micr_line {m.state}", ["micr_line"])
        if not (m.usable and isinstance(m.value, dict)):
            return self.fail(ctx, f"MICR line does not match a known layout ({m.raw_text!r})", ["micr_line"])
        layout = m.value.get("layout")
        fam = ctx.format_family()
        allowed = ((ctx.cfg.get("formats") or {}).get(fam) or {}).get("micr_layouts")
        if allowed is not None and layout not in allowed:  # format-specific parameter (Phase 7)
            return self.fail(ctx, f"MICR layout {layout} is not one observed on {fam} cheques {allowed}", ["micr_line"],
                             layout=layout, expected_layouts=allowed)
        return self.ok(ctx, f"MICR structure valid ({layout}); optical read only", ["micr_line"], layout=layout,
                       expected_layouts=allowed)


class EX06MicrBankVsIfsc(Rule):
    """Bank metadata: the IFSC-prefix -> MICR bank-code table only covers the CTS-2010 (synthetic) banks. There is no
    authoritative table for the real IDRBT banks in config, so the rule is CTS-2010-scoped (Phase 7)."""

    id, name = "EX-06", "MICR bank code matches IFSC bank"
    scope = "cts2010"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        m, i = ctx.f("micr_line"), ctx.f("ifsc")
        deps = ["micr_line", "ifsc"]
        if not (m.usable and isinstance(m.value, dict) and i.usable):
            return self.not_checked(ctx, "needs both a parsed MICR line and an IFSC", deps)
        mapping: dict = ctx.cfg.get("bank_codes", {})
        prefix = str(i.value)[:4]
        expected = mapping.get(prefix)
        if expected is None:
            return self.not_checked(ctx, f"no MICR bank-code mapping for IFSC prefix {prefix}", deps)
        got = m.value.get("bank_code")
        if got == expected:
            return self.ok(ctx, f"MICR bank code {got} matches {prefix}", deps)
        return self.fail(ctx, f"MICR bank code {got} != expected {expected} for {prefix}", deps)


class EX07RequiredRegions(Rule):
    id, name = "EX-07", "required regions present"
    REGIONS = ("payee", "amount_words", "amount_figures", "date", "signature", "micr_line")

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        missing = [r for r in self.REGIONS if ctx.f(r).state == "not_detected"]
        fallback = [r for r in self.REGIONS if ctx.f(r).source == "template_fallback"]
        if missing:
            # absence comes from an uncalibrated detector -> never 'verified'
            return self._r(ctx, "fail_unverified", f"regions not found: {missing}", list(missing), missing=missing, template_fallback=fallback)
        if fallback:
            return self._r(ctx, "fail_unverified", f"regions only located by template fallback: {fallback}", fallback, template_fallback=fallback)
        return self.ok(ctx, "all required regions detected")


# ------------------------------------------------------------------------------------------ RL


class RL01Stale(Rule):
    id, name = "RL-01", "stale cheque (older than validity period)"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        d = ctx.f("date")
        if not d.usable:
            return self.not_checked(ctx, "no usable date", ["date"])
        issued = dt.date.fromisoformat(str(d.value))
        months = int(ctx.cfg.get("stale_months", 3))
        valid_until = add_months(issued, months)
        if ctx.today > valid_until:
            return self.fail(ctx, f"stale: dated {issued}, valid until {valid_until}, presented {ctx.today}", ["date"],
                             valid_until=valid_until.isoformat(), return_reason="cheque is stale (out of date)")
        return self.ok(ctx, f"within validity (until {valid_until})", ["date"], valid_until=valid_until.isoformat())


class RL02PostDated(Rule):
    id, name = "RL-02", "post-dated cheque"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        d = ctx.f("date")
        if not d.usable:
            return self.not_checked(ctx, "no usable date", ["date"])
        issued = dt.date.fromisoformat(str(d.value))
        if issued > ctx.today:
            return self.fail(ctx, f"post-dated: {issued} is after {ctx.today}", ["date"], release_date=issued.isoformat())
        return self.ok(ctx, "not post-dated", ["date"])


class RL03Alteration(Rule):
    id, name = "RL-03", "alteration / tampering detection"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        return self.not_checked(ctx, f"{COMPONENT_UNAVAILABLE}: no alteration detector yet (never reported as pass)")


class RL04BearerCrossing(Rule):
    id, name = "RL-04", "bearer / crossing information"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        return self.not_checked(ctx, f"{COMPONENT_UNAVAILABLE}: no bearer-strike / crossing detector yet")


# ------------------------------------------------------------------------------------------ AC


class _AccountRule(Rule):
    account_rule = True

    def _account(self, ctx: RuleContext) -> tuple[str | None, CheckResult | None]:
        acc = ctx.account_number()
        if acc is None:
            return None, self.not_checked(ctx, "account number not read", ["account_number"])
        return acc, None


class AC01Active(_AccountRule):
    id, name = "AC-01", "account exists and is active"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        a = ctx.bank_call(f"acc:{acc}", ctx.bank.account if ctx.bank else None, acc)
        if not a.available:
            return self.not_checked(ctx, a.reason or COMPONENT_UNAVAILABLE, ["account_number"])
        if not a.found:
            # A lookup miss cannot distinguish "no such account" from a misread number -> never verified.
            return self._r(ctx, "fail_unverified", "account not found at bank (could be a misread account number)",
                           ["account_number"], return_reason="account does not exist")
        if a.data.get("status") != "active":
            return self.fail(ctx, f"account status {a.data.get('status')}", ["account_number"], return_reason="account closed/frozen")
        return self.ok(ctx, "account active", ["account_number"])


class AC02LeafIssued(_AccountRule):
    id, name = "AC-02", "cheque leaf issued to this account"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        chq = ctx.cheque_number()
        if chq is None:
            return self.not_checked(ctx, "cheque number not read (MICR)", ["micr_line"])
        s = ctx.bank_call(f"chq:{acc}:{chq}", ctx.bank.cheque_status if ctx.bank else None, acc, chq, ctx.cheque_ref)
        if not s.available:
            return self.not_checked(ctx, s.reason or COMPONENT_UNAVAILABLE, ["account_number", "micr_line"])
        if not s.found:  # unknown account (possibly a misread number): issuance cannot be judged
            return self.not_checked(ctx, "account not found at bank: cheque-book status unknown", ["account_number"])
        if not s.data.get("issued"):
            return self.fail(ctx, f"cheque {chq} not issued to this account", ["account_number", "micr_line"],
                             return_reason="cheque leaf not issued to drawer")
        return self.ok(ctx, f"leaf {chq} issued", ["account_number", "micr_line"])


class AC03StopPayment(_AccountRule):
    id, name = "AC-03", "stop payment"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        chq = ctx.cheque_number()
        if chq is None:
            return self.not_checked(ctx, "cheque number not read (MICR)", ["micr_line"])
        s = ctx.bank_call(f"chq:{acc}:{chq}", ctx.bank.cheque_status if ctx.bank else None, acc, chq, ctx.cheque_ref)
        if not s.available:
            return self.not_checked(ctx, s.reason or COMPONENT_UNAVAILABLE, ["account_number", "micr_line"])
        if not s.found:
            return self.not_checked(ctx, "account not found at bank: stop-payment status unknown", ["account_number"])
        if s.data.get("stopped"):
            return self.fail(ctx, "stop payment registered", ["account_number", "micr_line"], return_reason="payment stopped by drawer")
        return self.ok(ctx, "no stop payment", ["account_number", "micr_line"])


class AC04Funds(_AccountRule):
    id, name = "AC-04", "sufficient funds"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        amount, deps = ctx.amount_paise()
        if amount is None:
            return self.not_checked(ctx, "amount not read", ["amount_figures", "amount_words"])
        b = ctx.bank_call(f"bal:{acc}", ctx.bank.balance if ctx.bank else None, acc)
        if not b.available:
            return self.not_checked(ctx, b.reason or COMPONENT_UNAVAILABLE, ["account_number"] + deps)
        bal = int(b.data.get("balance_paise", 0))
        if bal < amount:
            return self.fail(ctx, "insufficient funds", ["account_number"] + deps, return_reason="funds insufficient",
                             amount_paise=amount)
        return self.ok(ctx, "funds sufficient", ["account_number"] + deps, amount_paise=amount)


class AC05PositivePay(_AccountRule):
    id, name = "AC-05", "Positive Pay confirmation"

    def requirement(self, ctx: RuleContext) -> Requirement:
        amount, _ = ctx.amount_paise()
        thr = int(ctx.cfg["positive_pay"]["threshold_paise"])
        return "required" if amount is not None and amount >= thr else "optional"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        chq = ctx.cheque_number()
        amount, deps = ctx.amount_paise()
        if chq is None or amount is None:
            return self.not_checked(ctx, "needs cheque number and amount", ["micr_line"] + deps)
        p = ctx.bank_call(f"pp:{acc}:{chq}", ctx.bank.positive_pay if ctx.bank else None, acc, chq)
        if not p.available:
            return self.not_checked(ctx, p.reason or COMPONENT_UNAVAILABLE, ["account_number", "micr_line"] + deps)
        all_deps = ["account_number", "micr_line", "date", "payee"] + deps
        if not p.found:
            if self.requirement(ctx) == "required":
                return self.fail(ctx, "no Positive Pay entry for a cheque at/above the threshold", all_deps, mismatch=["missing"])
            return self.ok(ctx, "below Positive Pay threshold; no entry needed", all_deps)
        e = p.data
        mism = []
        if int(e.get("amount_paise", -1)) != amount:
            mism.append("amount")
        d = ctx.f("date")
        if d.usable and e.get("date") and str(d.value) != str(e.get("date")):
            mism.append("date")
        pay = ctx.f("payee")
        if pay.usable:
            from rapidfuzz import fuzz

            sim = fuzz.token_sort_ratio(" ".join(str(pay.value).upper().split()), " ".join(str(e.get("payee", "")).upper().split())) / 100
            if sim < float(ctx.cfg["positive_pay"]["payee_min_similarity"]):
                mism.append("payee")
        if mism:
            return self.fail(ctx, f"Positive Pay mismatch: {mism}", all_deps, mismatch=mism)
        return self.ok(ctx, "matches Positive Pay entry", all_deps)


class AC06Duplicate(_AccountRule):
    id, name = "AC-06", "duplicate presentment"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        chq = ctx.cheque_number()
        if chq is None:
            return self.not_checked(ctx, "cheque number not read (MICR)", ["micr_line"])
        s = ctx.bank_call(f"chq:{acc}:{chq}", ctx.bank.cheque_status if ctx.bank else None, acc, chq, ctx.cheque_ref)
        if not s.available:
            return self.not_checked(ctx, s.reason or COMPONENT_UNAVAILABLE, ["account_number", "micr_line"])
        if not s.found:
            return self.not_checked(ctx, "account not found at bank: presentment history unknown", ["account_number"])
        if s.data.get("presented_before"):
            return self.fail(ctx, f"cheque already presented at {s.data.get('presented_at')}", ["account_number", "micr_line"],
                             return_reason="duplicate presentment")
        return self.ok(ctx, "not presented before", ["account_number", "micr_line"])


# ------------------------------------------------------------------------------------------ SG / TM


class SG01Signature(_AccountRule):
    id, name = "SG-01", "signature verification"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        """pass (<= t_low) | fail_verified (> t_high) | fail_unverified (uncertain band) | not_checked(reason).

        Thresholds were chosen on public-dataset validation signers. A visual-similarity signal only —
        never a forensic or legal finding.
        """
        s = ctx.signature
        extra = {k: v for k, v in (s or {}).items() if k not in ("reason", "band")}
        if s is None or s.get("status") == "component_unavailable":
            why = str((s or {}).get("reason", "signature verifier not available"))
            reason = why if why.startswith(COMPONENT_UNAVAILABLE) else f"{COMPONENT_UNAVAILABLE}: {why}"
            return self.not_checked(ctx, reason, ["signature"], **extra)
        if s.get("status") == "missing_reference":
            return self.not_checked(ctx, f"missing_reference: {s.get('reason')}", ["signature"], **extra)
        if s.get("status") == "no_crop":
            return self._r(ctx, "fail_unverified", "no signature region found on the cheque", ["signature"], band="uncertain", **extra)
        band = s.get("band")
        details = extra
        from_template = s.get("crop_source") == "template_fallback"
        if band == "match" and not from_template:
            return self.ok(ctx, "signature within accept threshold of a reference", ["signature"], band=band, **details)
        if band == "mismatch" and not from_template:
            return self._r(ctx, "fail_verified", "signature distance above reject threshold for a required signatory",
                           ["signature"], band=band, **details)
        reason = "signature in uncertain band" if band == "uncertain" else f"signature {band} but region only from template fallback"
        return self._r(ctx, "fail_unverified", reason, ["signature"], band="uncertain", raw_band=band, **details)


class TM02Behaviour(_AccountRule):
    id, name = "TM-02", "behaviour vs account history"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        acc, nc = self._account(ctx)
        if nc:
            return nc
        amount, deps = ctx.amount_paise()
        if amount is None:
            return self.not_checked(ctx, "amount not read", ["amount_figures", "amount_words"])
        h = ctx.bank_call(f"hist:{acc}", ctx.bank.history if ctx.bank else None, acc)
        if not h.available:
            return self.not_checked(ctx, h.reason or COMPONENT_UNAVAILABLE, ["account_number"])
        amounts = [int(x["amount_paise"]) for x in h.data.get("items", [])]
        payees = {" ".join(str(x.get("payee", "")).upper().split()) for x in h.data.get("items", [])}
        b = ctx.cfg["behaviour"]
        flags = []
        if len(amounts) >= int(b["min_history"]):
            p90 = statistics.quantiles(amounts, n=10)[-1] if len(amounts) >= 2 else amounts[0]
            if amount > float(b["amount_vs_typical_factor"]) * p90:
                flags.append(f"amount {amount} > {b['amount_vs_typical_factor']}x typical p90 {int(p90)}")
        pay = ctx.f("payee")
        if pay.usable and amount >= int(b["large_amount_paise"]) and " ".join(str(pay.value).upper().split()) not in payees:
            flags.append("new payee on a large amount")
        if len(amounts) < int(b["min_history"]) and not flags:
            return self.not_checked(ctx, f"history too short ({len(amounts)} items)", ["account_number"])
        if flags:
            return self._r(ctx, "fail_unverified", "; ".join(flags), ["account_number", "payee"] + deps, flags=flags)
        return self.ok(ctx, "consistent with account history", ["account_number"] + deps)


class FM01FormatIdentified(Rule):
    """Phase 3: the cheque's layout format was identified (or chosen by a person) - an UNKNOWN layout must be
    reviewed, never silently processed as CTS-2010."""

    id, name = "FM-01", "cheque format identified"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        f = ctx.cheque_format
        if not f or f.get("status") == "unavailable":
            why = (f or {}).get("reasons", ["format identification not recorded for this cheque"])
            return self.not_checked(ctx, f"{why[0] if why else 'format identifier unavailable'}", [])
        status, fmt = f.get("status"), f.get("format")
        if status == "identified":
            return self.ok(ctx, f"layout {f.get('layout')} (similarity {f.get('similarity')}, margin {f.get('margin')}; "
                                f"index {f.get('index_version')})", [], format=fmt, selection="automatic")
        if status == "manual":
            auto = f.get("automatic_prediction") or {}
            if auto.get("status") == "identified" and auto.get("format") != fmt:
                return self._r(ctx, "fail_unverified", f"format chosen manually ({fmt}) contradicts the confident automatic "
                               f"identification ({auto.get('format')}, layout {auto.get('layout')}): human review required", [],
                               format=fmt, selection="manual", automatic=auto.get("format"))
            return self.ok(ctx, f"format chosen manually ({fmt}; who and why: audit log); automatic result: "
                                f"{auto.get('format', 'not available')} ({auto.get('status', '-')})", [], format=fmt, selection="manual")
        reason = (f.get("reasons") or ["no known layout matched"])[0]
        return self._r(ctx, "fail_unverified", f"cheque format not identified ({reason}); fields were located by the detector "
                       f"only (no template fallback): human review required", [], format="unknown", layout=f.get("layout"))


# ------------------------------------------------------------------------------------------ format-specific (Phase 7)


class _Arrangement(Rule):
    """Relative field arrangement for ONE format family. Only relations listed under
    rules.yaml formats.<family>.arrangement are checked - each was measured to hold on that family's dev/train data
    (eval/rule_applicability.py). A violation is never 'verified': box positions come from an uncalibrated detector."""

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        from .layout_relations import RELATION_FIELDS, evaluate

        names = list(((ctx.cfg.get("formats") or {}).get(self.scope) or {}).get("arrangement") or [])
        if not names:
            return self._r(ctx, "not_applicable", f"no field-arrangement relation has been verified for {self.scope}")
        if ctx.geometry is None or ctx.image_size is None:
            return self.not_checked(ctx, f"{COMPONENT_UNAVAILABLE}: no detection geometry recorded for this cheque")
        res = evaluate(ctx.geometry, ctx.image_size[0], names)
        deps = sorted({f for n in names for f in RELATION_FIELDS[n]})
        violated = [n for n, v in res.items() if v is False]
        if violated:
            return self._r(ctx, "fail_unverified", f"field arrangement unusual for {self.scope}: {violated} "
                           "(detector boxes may be misplaced, or the leaf is not this format)", deps, relations=res)
        if all(v is None for v in res.values()):
            return self.not_checked(ctx, "arrangement undetermined: needed fields missing or only placed by template fallback",
                                    deps, relations=res)
        return self.ok(ctx, f"field arrangement consistent with {self.scope}", deps, relations=res)


class CT01Arrangement(_Arrangement):
    id, name = "CT-01", "CTS-2010 field arrangement (MICR band, date, signature)"
    scope = "cts2010"


class ID02Arrangement(_Arrangement):
    id, name = "ID-02", "IDRBT field arrangement (MICR band, date, signature)"
    scope = "idrbt"


class ID01LayoutBankVsIfsc(Rule):
    """The identified IDRBT bank layout must belong to the bank named by the IFSC prefix (public RBI bank codes in
    rules.yaml formats.idrbt.layout_ifsc_prefix). A mismatch means a misidentified layout, a misread IFSC or a leaf
    that does not belong to that bank - a human looks."""

    id, name = "ID-01", "IDRBT bank layout matches IFSC bank"
    scope = "idrbt"

    def evaluate(self, ctx: RuleContext) -> CheckResult:
        layout = ctx.layout()
        mapping = ((ctx.cfg.get("formats") or {}).get("idrbt") or {}).get("layout_ifsc_prefix") or {}
        if layout is None or layout not in mapping:
            return self.not_checked(ctx, f"bank layout not known (layout {layout!r}; manual selection or unmapped)")
        i = ctx.f("ifsc")
        if not i.usable:
            return self.not_checked(ctx, f"ifsc {i.state} / unreadable", ["ifsc"])
        exp, got = mapping[layout], str(i.value)[:4]
        if got == exp:
            return self.ok(ctx, f"IFSC bank {got} matches layout {layout}", ["ifsc"], layout=layout)
        return self.fail(ctx, f"IFSC bank {got} does not match layout {layout} (expected {exp})", ["ifsc"],
                         layout=layout, expected_prefix=exp, ifsc_prefix=got)


CATALOGUE: tuple[type[Rule], ...] = (
    IQ01ImageQuality, EX01WordsEqualFigures, EX02WordsGrammar, EX03ValidDate, EX04Ifsc, EX05MicrStructure,
    EX06MicrBankVsIfsc, EX07RequiredRegions, RL01Stale, RL02PostDated, RL03Alteration, RL04BearerCrossing,
    AC01Active, AC02LeafIssued, AC03StopPayment, AC04Funds, AC05PositivePay, AC06Duplicate, SG01Signature, TM02Behaviour,
    FM01FormatIdentified, CT01Arrangement, ID01LayoutBankVsIfsc, ID02Arrangement,
)

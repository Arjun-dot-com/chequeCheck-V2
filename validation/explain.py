"""Decision explanations (Phase 7): for every check - rule id, outcome, evidence, the field values it used (with their
state and confidence), its format applicability - and, for the decision, WHY it was reviewed / rejected / held.

Works on plain dicts (the shape Orchestrator.result() returns), so the API and offline tools share it:

    explain(decision, checks, fields, cheque_format) -> dict
"""

from __future__ import annotations

from typing import Any

STEP_LABEL = {1: "image quality failure -> recapture", 2: "verified hard failure -> reject",
              3: "post-dated cheque -> on hold", 4: "uncertain critical fields / required checks -> needs review",
              5: "Positive Pay mismatch -> needs review", 6: "high risk -> needs review",
              7: "every critical requirement satisfied -> approved"}
_KIND = {"pass": "passed", "fail_verified": "failed (verified: every input field confident)",
         "fail_unverified": "failed (unverified: an input field is not confident, or the evidence cannot be verified)",
         "not_checked": "not checked", "not_applicable": "not applicable"}


def _check_view(c: dict, fields: dict[str, dict]) -> dict:
    d = dict(c.get("details") or {})
    deps = list(c.get("depends_on") or d.pop("depends_on", []) or [])
    inputs = c.get("inputs") or d.pop("inputs", None) or {
        f: {k: (fields.get(f) or {}).get(k) for k in ("state", "value", "raw_text", "confidence", "source")} for f in deps}
    scope = c.get("scope") or d.pop("scope", "universal")
    applicability = c.get("applicability") or d.pop("applicability", "")
    for k in ("depends_on", "inputs", "scope", "applicability"):
        d.pop(k, None)
    return {"rule_id": c["rule_id"], "outcome": c["outcome"], "outcome_meaning": _KIND.get(c["outcome"], c["outcome"]),
            "requirement": c.get("requirement"), "hard": bool(c.get("hard")), "scope": scope, "applicability": applicability,
            "reason": c.get("reason"), "evidence": d, "source_fields": inputs}


def explain(decision: dict | None, checks: list[dict], fields: dict[str, dict], cheque_format: dict | None) -> dict[str, Any]:
    views = [_check_view(c, fields) for c in checks]
    by = {v["rule_id"]: v for v in views}
    fmt = cheque_format or {}
    out: dict[str, Any] = {
        "format": {"format": fmt.get("format", "unavailable"), "status": fmt.get("status", "unavailable"),
                   "layout": fmt.get("layout"), "selection": fmt.get("selection")},
        "checks_by_scope": {s: [v for v in views if v["scope"] == s] for s in ("universal", "cts2010", "idrbt")},
    }
    if decision is None:
        out["decision"] = None
        return out
    triggers = []
    for r in decision.get("reasons", []):
        key, _, text = str(r).partition(": ")
        t: dict[str, Any] = {"key": key, "why": text or r}
        if key in by:
            t["check"] = by[key]
        elif key.startswith("field:"):
            f = key.split(":", 1)[1]
            t["field"] = {"name": f, **{k: (fields.get(f) or {}).get(k) for k in ("state", "value", "raw_text", "confidence", "source")}}
        triggers.append(t)
    out["decision"] = {"outcome": decision.get("outcome"), "step": decision.get("step"),
                       "step_meaning": STEP_LABEL.get(int(decision.get("step") or 0), "?"),
                       "deciding_rule": decision.get("deciding_rule"), "return_reasons": decision.get("return_reasons", []),
                       "release_date": decision.get("release_date"), "triggers": triggers}
    out["summary"] = {"not_checked_required": [v["rule_id"] for v in views if v["outcome"] == "not_checked" and v["requirement"] == "required"],
                      "not_checked_optional": [v["rule_id"] for v in views if v["outcome"] == "not_checked" and v["requirement"] == "optional"],
                      "not_applicable": [v["rule_id"] for v in views if v["outcome"] == "not_applicable"],
                      "failed": [v["rule_id"] for v in views if v["outcome"].startswith("fail")]}
    return out

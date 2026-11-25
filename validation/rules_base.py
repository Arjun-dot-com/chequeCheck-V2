"""Rules engine foundations: check results, context, bank view protocol.

Outcome vocabulary (rule 3): pass | fail_verified | fail_unverified | not_checked | not_applicable.
* A failure that depends on any field that is not ``confident`` is ``fail_unverified``.
* ``not_checked`` always carries a reason and is NEVER treated as pass or as low risk.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal, Protocol

import yaml
from pydantic import BaseModel, Field

Outcome = Literal["pass", "fail_verified", "fail_unverified", "not_checked", "not_applicable"]
Requirement = Literal["required", "optional"]
Mode = Literal["presenting", "paying"]
DEFAULT_RULES_CFG = Path(__file__).resolve().parents[1] / "config" / "rules.yaml"


class CheckResult(BaseModel):
    rule_id: str
    name: str
    outcome: Outcome
    requirement: Requirement
    hard: bool = False
    reason: str
    depends_on: list[str] = Field(default_factory=list)  # field names the outcome relied on
    details: dict[str, object] = Field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return self.outcome in ("fail_verified", "fail_unverified")


class FieldView(BaseModel):
    """What the rules see of one extracted field (built from a ReadResult)."""

    state: Literal["confident", "uncertain", "not_detected", "unsupported"]
    value: object = None  # value_normalised
    raw_text: str | None = None
    confidence: float | None = None
    evidence: list[dict] = Field(default_factory=list)
    source: str | None = None  # detector | template_fallback

    @property
    def usable(self) -> bool:
        return self.state in ("confident", "uncertain") and self.value is not None


class BankAnswer(BaseModel):
    available: bool
    found: bool = True
    data: dict = Field(default_factory=dict)
    reason: str | None = None


class BankView(Protocol):
    def account(self, number: str) -> BankAnswer: ...
    def cheque_status(self, number: str, cheque_no: str, exclude_ref: str | None = None) -> BankAnswer: ...
    def balance(self, number: str) -> BankAnswer: ...
    def positive_pay(self, number: str, cheque_no: str) -> BankAnswer: ...
    def history(self, number: str) -> BankAnswer: ...


class QualityMetrics(BaseModel):
    width_px: int
    height_px: int
    laplacian_var: float
    glare_frac: float
    skew_deg: float


class RuleContext(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    mode: Mode
    fields: dict[str, FieldView]
    today: dt.date
    cfg: dict
    quality: QualityMetrics | None = None
    bank: object | None = None  # BankView or None (unavailable)
    cheque_ref: str | None = None  # our cheque id (duplicate-presentment exclusion on replay/retry)
    signature: dict | None = None  # filled by Phase 5
    cache: dict = Field(default_factory=dict)

    def f(self, name: str) -> FieldView:
        return self.fields.get(name) or FieldView(state="not_detected")

    def amount_paise(self) -> tuple[int | None, list[str]]:
        """Amount for account rules: figures value if present, else words (words==figures is EX-01's job).

        Depends on BOTH amount fields: a failure based on the amount can only be *verified* when both
        independent reads are confident (final evaluation found a confident words misread causing a wrong
        verified 'insufficient funds' while the figures read was uncertain)."""
        fig, words = self.f("amount_figures"), self.f("amount_words")
        deps = ["amount_figures", "amount_words"]
        if fig.usable and isinstance(fig.value, int):
            return fig.value, deps
        if words.usable and isinstance(words.value, int):
            return words.value, deps
        return None, []

    def account_number(self) -> str | None:
        a = self.f("account_number")
        return str(a.value) if a.usable else None

    def cheque_number(self) -> str | None:
        m = self.f("micr_line")
        if m.usable and isinstance(m.value, dict):
            return m.value.get("cheque_number")  # type: ignore[return-value]
        return None

    def bank_call(self, key: str, fn, *args) -> BankAnswer:  # noqa: ANN001
        if self.bank is None:
            return BankAnswer(available=False, reason="component_unavailable: mock bank not configured")
        if key not in self.cache:
            self.cache[key] = fn(*args)
        return self.cache[key]


def load_rules_config(path: str | Path = DEFAULT_RULES_CFG) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if "version" not in cfg:
        raise ValueError(f"{path}: rules config must carry a version")
    return cfg

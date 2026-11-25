"""Ground-truth schema shared by the synthetic generator, printout loader and eval harness.

Money is always integer paise. Boxes are pixel ``[x1, y1, x2, y2]`` in the
coordinates of the saved image (after augmentation).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# YOLO class order is part of the dataset contract — do not reorder.
YOLO_CLASSES: tuple[str, ...] = (
    "bank_block",
    "ifsc",
    "account_number",
    "payee",
    "amount_words",
    "amount_figures",
    "date",
    "signature",
    "micr_line",
)

EvalGroup = Literal["synthetic", "public", "printout"]
GT_SCHEMA_VERSION = "gt-1.0.0"


class FieldGT(BaseModel):
    """Ground truth for one cheque field."""

    text: str | None = None  # exactly what is written/printed (None for signature)
    normalised: dict[str, str | int | None] = Field(default_factory=dict)
    font: str | None = None  # font family used to render it (synthetic only)
    handwritten: bool = False
    meta: dict[str, object] = Field(default_factory=dict)


class ChequeGT(BaseModel):
    """One ground-truth record (one line of gt.jsonl)."""

    schema_version: str = GT_SCHEMA_VERSION
    image_id: str
    image_path: str  # relative to the gt.jsonl directory
    group: EvalGroup
    split: str | None = None
    image_width: int | None = None
    image_height: int | None = None
    fields: dict[str, FieldGT]
    boxes: dict[str, list[list[float]]] = Field(default_factory=dict)  # class -> list of xyxy
    cheque_quad: list[list[float]] | None = None  # 4 corners (TL, TR, BR, BL) in image px
    signatory_id: str | None = None
    account_id: str | None = None
    fonts: dict[str, str] = Field(default_factory=dict)  # role -> font family
    flags: dict[str, object] = Field(default_factory=dict)  # strike_bearer, crossing, micr_font, ...
    augmentation: dict[str, object] = Field(default_factory=dict)
    generator: dict[str, object] = Field(default_factory=dict)  # config version, seed, etc.


class SignatoryRecord(BaseModel):
    signatory_id: str
    name: str
    signature_font: str
    ref_signatures: list[str]  # paths relative to the dataset root


class PositivePayEntry(BaseModel):
    cheque_number: str
    amount_paise: int
    payee: str
    date_iso: str


class AccountRecord(BaseModel):
    account_id: str
    split: str
    account_number: str
    account_type: Literal["savings", "current"]
    ifsc: str
    micr_code: str
    bank_name: str
    branch: str
    holders: list[str]
    signatories: list[SignatoryRecord]
    signing_rule: Literal["any_one", "jointly"]
    cheque_book_start: str
    cheque_book_end: str
    balance_paise: int
    status: Literal["active"] = "active"
    positive_pay: list[PositivePayEntry] = Field(default_factory=list)


class ChequeIssueRecord(BaseModel):
    image_id: str
    split: str
    account_id: str
    cheque_number: str
    signatory_id: str
    amount_paise: int


class BankSeed(BaseModel):
    version: str
    generator_config_version: str
    accounts: list[AccountRecord]
    cheques: list[ChequeIssueRecord]

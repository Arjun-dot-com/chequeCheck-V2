"""Generate the curated demo cheques (one per decision path) for TODAY's date.

    python -m demo.make_demo [--date YYYY-MM-DD]   -> demo/cases/*.png + demo/cases.json

Deterministic: every random choice is seeded (account plan from config/synth.yaml's seed, signature rng 0,
render rng 1), so the same --date and the same data/synth/v1/bank_seed.json give byte-identical images.

Uses the synthetic generator's renderer (no augmentation, a legible handwriting font) and accounts that
exist in the mock bank: synthetic test-split accounts from bank_seed.json and the hand-written demo
accounts (mock_bank/seed.py). Fictional banks only; every image carries the "SYNTHETIC SPECIMEN" mark.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import cv2
import numpy as np

from cv_core.readers.amount_words import parse_amount_words
from mock_bank.seed import DEMO_ACCOUNTS, DEMO_IFSC_PREFIX
from synth.numwords import parse_figures_paise
from synth.generate import font_pools, load_config, plan_accounts, resolve_assets
from synth.handwriting import sample_signature_style
from synth.micr import MicrFields
from synth.names import FICTIONAL_BANKS, FictionalBank
from synth.numwords import WordStyle, amount_to_figures, amount_to_words
from synth.render import ChequeSpec, HandwrittenContent, PrintedStyle, render_cheque

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "demo" / "cases"
DEMO_BANK = FictionalBank(name="Demo Fictional Bank", ifsc_prefix=DEMO_IFSC_PREFIX, micr_bank_code="799",
                          tagline="Demo only", logo_shape="square")


def _hand(assets, payee: str, words_paise: int, figures_paise: int, date: dt.date, signature, ink=(20, 40, 140)) -> HandwrittenContent:  # noqa: ANN001
    fam = "Kalam" if "Kalam" in assets.hand_fonts else next(iter(assets.hand_fonts))
    fp = (fam, assets.hand_fonts[fam])
    return HandwrittenContent(
        payee=payee, words=amount_to_words(words_paise, WordStyle()), figures=amount_to_figures(figures_paise), date=date,
        fonts={k: fp for k in ("payee", "words", "figures", "date", "crossing")}, ink_rgb=ink, signature=signature,
        strike_bearer=False, crossing=False, crossing_text=None, words_force_break=False,
        params={"size_factor": 1.05, "slant": 0.0, "slant_jitter": 0.5, "size_jitter": 0.02, "wobble": 0.5, "stroke": 1})


def build(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    cfg = load_config(REPO / "config" / "synth.yaml")
    cfg["fonts"]["dir"] = str(REPO / "data" / "fonts")
    cfg["micr"]["micr_font_path"] = str(REPO / "data" / "fonts" / "micr" / "GnuMICR.otf")
    assets = resolve_assets(cfg)
    seed_doc = json.loads((REPO / "data" / "synth" / "v1" / "bank_seed.json").read_text(encoding="utf-8"))
    seeded = {a["account_id"]: a for a in seed_doc["accounts"]}
    plans = plan_accounts(cfg, assets, "test", sum(1 for a in seed_doc["accounts"] if a["split"] == "test") * 4,
                          font_pools(cfg, assets)["test"])
    # prefer a funded test account with a Positive Pay entry and one signatory; relax step by step on small
    # (smoke-size) datasets. Without any Positive Pay entry the Positive Pay case is skipped (reported).
    def score(p) -> tuple[int, int, int, int]:  # noqa: ANN001
        a = seeded[p.record.account_id]
        return (bool(a["positive_pay"]), len(p.record.signatories) == 1, a["balance_paise"] >= 20_00_000 * 100, a["balance_paise"])
    acc = max(plans, key=score)
    rec = acc.record
    pp_entries = seeded[rec.account_id]["positive_pay"]
    pp = pp_entries[0] if pp_entries else None
    bank = FICTIONAL_BANKS[acc.bank_index]

    def synth_spec(hand: HandwrittenContent, cheque_no: str) -> ChequeSpec:
        return ChequeSpec(bank=bank, branch=acc.branch_area, city=acc.city, state=acc.state, ifsc=rec.ifsc,
                          account_number=rec.account_number, account_type=rec.account_type, holders=rec.holders,
                          micr=MicrFields(cheque_number=cheque_no, micr_code=rec.micr_code, account_short=rec.account_number[-6:], txn_code="10"),
                          micr_fonts=assets.micr, printed=acc.printed, pantograph_seed=acc.pantograph_seed, hand=hand)

    def demo_spec(number: str, holder: str, hand: HandwrittenContent, cheque_no: str) -> ChequeSpec:
        printed = PrintedStyle(regular_path=assets.printed_pairs[0][0], bold_path=assets.printed_pairs[0][1], family="demo",
                               rupee_font_path=assets.rupee_font, bank_color=(60, 60, 120), tint_color=(170, 170, 200))
        return ChequeSpec(bank=DEMO_BANK, branch="Demo Road", city="Pune", state="Maharashtra", ifsc=f"{DEMO_IFSC_PREFIX}0000001",
                          account_number=number, account_type="savings", holders=[holder],
                          micr=MicrFields(cheque_number=cheque_no, micr_code="411799001", account_short=number[-6:], txn_code="10"),
                          micr_fonts=assets.micr, printed=printed, pantograph_seed=7, hand=hand)

    sig = acc.signature_styles[0]
    start = int(rec.cheque_book_start)
    pp_no = pp["cheque_number"] if pp else None
    free_no = f"{start + 1 if f'{start + 1:06d}' != pp_no else start + 2:06d}"
    rng = np.random.default_rng(0)
    demo_sig = sample_signature_style(rng, "demo_sig", "Demo Holder", "Kalam", assets.hand_fonts.get("Kalam", next(iter(assets.hand_fonts.values()))))
    d_ok = today - dt.timedelta(days=5)
    A = 25_000 * 100  # below the Positive Pay threshold
    cases = [
        ("approved", "presenting", "APPROVED", "all-checks", synth_spec(_hand(assets, "Anita Traders", A, A, d_ok, sig), free_no),
         "clean cheque, words == figures, valid date"),
        # rules-1.2.0 (ex01_mismatch_always_review): a words/figures mismatch is NEVER auto-rejected - the system
        # routes it to review; the human (reviewer + mandatory checker) rejects it on the confirmed amounts.
        ("review_words_ne_figures_large", "presenting", "NEEDS_REVIEW", "EX-01", synth_spec(_hand(assets, "Anita Traders", 1_00_000 * 100, 75_000 * 100, d_ok, sig), free_no),
         "words Rs 1,00,000 vs figures Rs 75,000 - mismatches always go to review (policy); reviewer proposes REJECTED, checker confirms"),
        ("review_words_ne_figures", "presenting", "NEEDS_REVIEW", "EX-01", synth_spec(_hand(assets, "Anita Traders", 52_000 * 100, 25_000 * 100, d_ok, sig), free_no),
         "words Rs 52,000 vs figures Rs 25,000 - mismatches always go to review (policy); reviewer proposes REJECTED, checker confirms"),
        ("rejected_stale", "presenting", "REJECTED", "RL-01", synth_spec(_hand(assets, "Anita Traders", A, A, today - dt.timedelta(days=125), sig), free_no),
         "dated about 4 months ago"),
        ("on_hold_postdated", "presenting", "ON_HOLD", "RL-02", synth_spec(_hand(assets, "Anita Traders", A, A, today + dt.timedelta(days=20), sig), free_no),
         "dated 20 days ahead"),
        ("rejected_stop_payment", "paying", "REJECTED", "AC-03", demo_spec(DEMO_ACCOUNTS[2]["number"], DEMO_ACCOUNTS[2]["holders"][0],
                                                                           _hand(assets, "Ravi Kumar", A, A, d_ok, demo_sig), "000123"),
         f"demo account {DEMO_ACCOUNTS[2]['number']} has a stop payment on cheque 000123"),
        ("review_signature_missing_reference", "paying", "NEEDS_REVIEW", "SG-01", demo_spec(DEMO_ACCOUNTS[0]["number"], DEMO_ACCOUNTS[0]["holders"][0],
                                                                                           _hand(assets, "Ravi Kumar", A, A, d_ok, demo_sig), "000101"),
         f"demo account {DEMO_ACCOUNTS[0]['number']} has no reference signatures -> SG-01 not_checked(missing_reference)"),
    ]
    if pp is not None:
        cases.append(("review_positive_pay_mismatch", "paying", "NEEDS_REVIEW", "AC-05",
                      synth_spec(_hand(assets, pp["payee"], int(pp["amount_paise"]) + 5_000 * 100, int(pp["amount_paise"]) + 5_000 * 100, d_ok, sig), pp_no),
                      f"Positive Pay registered Rs {int(pp['amount_paise']) // 100:,}; cheque written for Rs 5,000 more"))
    else:
        print("NOTE: no Positive Pay entry in this bank seed (small dataset?) - Positive Pay demo case skipped")
    # what the human ends with when the intended system outcome is NEEDS_REVIEW but the case has a known resolution
    human_outcome = {"review_words_ne_figures_large": "REJECTED", "review_words_ne_figures": "REJECTED"}
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):  # drop cases renamed/removed since the last run
        old.unlink()
    manifest = []
    for name, mode, expected, rule, spec, note in cases:
        img = render_cheque(spec, 7.92, np.random.default_rng(1)).image
        path = OUT / f"{name}.png"
        cv2.imwrite(str(path), cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))
        manifest.append({"case": name, "file": f"demo/cases/{name}.png", "mode": mode, "expected": expected, "expected_rule": rule,
                         "human_outcome": human_outcome.get(name), "note": note, "account_last4": spec.account_number[-4:], "cheque_number": spec.micr.cheque_number,
                         "truth": {"payee": spec.hand.payee, "date": spec.hand.date.isoformat(),  # type: ignore[union-attr]
                                   "words": spec.hand.words, "figures": spec.hand.figures,  # type: ignore[union-attr]
                                   "words_paise": parse_amount_words(spec.hand.words).amount_paise,  # type: ignore[union-attr]
                                   "figures_paise": parse_figures_paise(spec.hand.figures),  # type: ignore[union-attr]
                                   "account_number": spec.account_number}})
    (REPO / "demo" / "cases.json").write_text(json.dumps({"generated_for_date": today.isoformat(), "cases": manifest}, indent=1),
                                              encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Generate the demo cheques (deterministic for a given --date).")
    ap.add_argument("--date", type=dt.date.fromisoformat, default=None,
                    help="reference 'today' (YYYY-MM-DD); default: the real today. Same date -> identical images.")
    args = ap.parse_args(argv)
    for m in build(args.date):
        print(f"{m['case']:38s} {m['mode']:10s} expect {m['expected']:13s} {m['file']}")


if __name__ == "__main__":
    main()

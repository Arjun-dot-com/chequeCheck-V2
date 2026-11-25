"""Cross-field corroboration of amount_figures by a confident amount_words (fix sprint item 1)."""

from __future__ import annotations

import datetime as dt

from cv_core.readers.base import Candidate, ReadResult
from cv_core.readers.corroboration import corroborate_amount_figures
from validation.rules_base import FieldView, RuleContext
from validation.rules_catalogue import EX01WordsEqualFigures

P = 12_500_000  # Rs 1,25,000


def words(state: str = "confident", value: int = P) -> ReadResult:
    return ReadResult(field="amount_words", state=state, value_normalised=value, raw_text="One Lakh Twenty Five Thousand",  # type: ignore[arg-type]
                      confidence=0.95, calibration="synthetic_only")


def figures(cands: list[str], state: str = "uncertain") -> ReadResult:
    c = [Candidate(text=t, score=0.9 - i * 0.1) for i, t in enumerate(cands)]
    from cv_core.readers.amount_figures import parse_amount_figures

    top = parse_amount_figures(cands[0]).amount_paise if cands else None
    return ReadResult(field="amount_figures", state=state, value_normalised=top, raw_text=cands[0] if cands else None,  # type: ignore[arg-type]
                      confidence=0.6, calibration="none", candidates=c)


def test_match_at_rank_1() -> None:
    f = corroborate_amount_figures(words(), figures(["1,25,000/-", "1,26,000/-"]))
    assert f.state == "confident" and f.calibration == "cross_field_corroboration" and f.confidence is None
    assert f.value_normalised == P
    ev = f.evidence[-1]
    assert ev["type"] == "cross_field_corroboration" and ev["outcome"] == "match" and ev["candidate_rank"] == 1
    assert ev["before"]["confidence"] == 0.6  # original reading kept on record


def test_match_at_rank_4() -> None:
    # rank 2 "12,500/-" parses to a different amount; note look-alikes like "1,2S,00O" WOULD match (S->5, O->0)
    f = corroborate_amount_figures(words(), figures(["1,26,000/-", "12,500/-", "1,85,000/-", "1,25,000/-", "125000"]))
    assert f.state == "confident" and f.value_normalised == P and f.raw_text == "1,25,000/-"
    assert f.evidence[-1]["candidate_rank"] == 4 and f.confidence is None


def test_match_only_within_top_5() -> None:
    f = corroborate_amount_figures(words(), figures(["1/-", "2/-", "3/-", "4/-", "5/-", "1,25,000/-"]))
    assert f.state == "uncertain" and f.evidence[-1]["outcome"] == "no_match" and f.evidence[-1]["candidates_checked"] == 5


def test_no_match_leaves_figures_unchanged_and_ex01_goes_to_review() -> None:
    f = corroborate_amount_figures(words(), figures(["75,000/-", "75,500/-"]))
    assert f.state == "uncertain" and f.value_normalised == 7_500_000 and f.calibration == "none" and f.confidence == 0.6
    ctx = RuleContext(mode="presenting", today=dt.date(2026, 11, 25), cfg={"hard_rules": ["EX-01"]}, fields={
        "amount_words": FieldView(state="confident", value=P), "amount_figures": FieldView(state=f.state, value=f.value_normalised)})
    assert EX01WordsEqualFigures().run(ctx).outcome == "fail_unverified"


def test_words_uncertain_no_corroboration() -> None:
    f = corroborate_amount_figures(words(state="uncertain"), figures(["1,25,000/-"]))
    assert f.state == "uncertain" and f.calibration == "none" and not f.evidence


def test_template_fallback_figures_never_promoted() -> None:
    f = corroborate_amount_figures(words(), figures(["1,25,000/-"]), figures_from_template=True)
    assert f.state == "uncertain" and f.evidence[-1]["outcome"] == "not_checked"


def test_ex01_mismatch_always_review_even_if_both_confident() -> None:
    cfg = {"hard_rules": ["EX-01"], "ex01_mismatch_always_review": True}
    ctx = RuleContext(mode="presenting", today=dt.date(2026, 11, 25), cfg=cfg, fields={
        "amount_words": FieldView(state="confident", value=P), "amount_figures": FieldView(state="confident", value=7_500_000)})
    r = EX01WordsEqualFigures().run(ctx)
    assert r.outcome == "fail_unverified" and r.details["policy"] == "ex01_mismatch_always_review"
    cfg_off = {"hard_rules": ["EX-01"], "ex01_mismatch_always_review": False}
    ctx2 = ctx.model_copy(update={"cfg": cfg_off})
    assert EX01WordsEqualFigures().run(ctx2).outcome == "fail_verified"  # the old behaviour is still reachable by config

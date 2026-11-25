"""Amount-in-words parser (Indian numbering) + candidate re-ranking.

Grammar (strict on purpose — a malformed reading must FAIL, not be guessed):

    amount   := [rupees] [paise_part]          (fillers 'rupees', 'rs', 'inr', 'only' are ignored)

Recogniser junk outside the amount is trimmed ONLY at structural anchors: text before the
first 'rupees' and after the last 'only' is dropped when it contains no number word.
    rupees   := [count<1000> CRORE] [count<100> LAKH] [count<100> THOUSAND] [below_1000]
    below_1000 := [unit<10> HUNDRED] ['and'] [below_100]
    below_100  := unit | teen | tens [unit]
    paise_part := 'and'/'&' below_100 PAISE  |  'and'/'&' PAISE below_100  |  below_100 PAISE (no rupees)

* 'lakh' / 'lac' / 'lakhs' / 'lacs' and 'crore' / 'crores' are synonyms; hyphens are spaces.
* A bare leading scale word ("Hundred Rupees", "Lakh Rupees") means one of it (recorded).
* Out-of-order or repeated scales ("five lakh two crore"), counts out of range
  ("one hundred thousand"), stray 'and', unknown tokens and zero amounts are parse failures.
* Fuzzy correction: tokens outside the vocabulary are corrected to the unique closest
  vocabulary word within a bounded OSA edit distance (by token length). Ties between
  words with different meanings are rejected. Every correction is recorded.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field
from rapidfuzz.distance import OSA  # Levenshtein + adjacent transposition ("eigth" -> "eight" = 1 edit)

from .base import Candidate, ReadResult, Thresholds, finalize

UNITS: dict[str, int] = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
TENS: dict[str, int] = {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
SCALE_CANON: dict[str, str] = {
    "hundred": "hundred", "thousand": "thousand",
    "lakh": "lakh", "lakhs": "lakh", "lac": "lakh", "lacs": "lakh", "lakh's": "lakh",
    "crore": "crore", "crores": "crore",
}
FILLERS = {"rupees", "rupee", "rs", "inr", "only"}
PAISE_WORDS = {"paise", "paisa"}
AND = "and"

VOCAB: dict[str, str] = {**{w: w for w in UNITS}, **{w: w for w in TENS}, **SCALE_CANON,
                         **{w: w for w in FILLERS}, **{w: "paise" for w in PAISE_WORDS}, AND: AND}


class ParseError(ValueError):
    pass


class WordsParse(BaseModel):
    ok: bool
    amount_paise: int | None = None
    reason: str | None = None
    tokens: list[str] = Field(default_factory=list)
    corrections: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _max_dist(token: str, limits: dict[str, int]) -> int:
    """Edit budget by token length: <=3 letters none, 4-7 one, >=8 two (OSA: a transposition is one edit)."""
    n = len(token)
    if n <= 3:
        return int(limits.get("short", 0))
    if n <= 7:
        return int(limits.get("medium", 1))
    return int(limits.get("long", 2))


def tokenize(text: str) -> list[str]:
    t = text.lower().replace("&", " and ").replace("₹", " ")
    t = re.sub(r"rs\.", " rs ", t)
    t = re.sub(r"[-/.,:;()=*'\"_]+", " ", t)
    return t.split()


def correct_tokens(tokens: list[str], limits: dict[str, int]) -> tuple[list[str], list[dict]]:
    """Map every token to its canonical vocabulary word; raise ParseError if impossible."""
    out: list[str] = []
    corrections: list[dict] = []
    vocab = list(VOCAB)
    for tok in tokens:
        if tok in VOCAB:
            out.append(VOCAB[tok])
            continue
        if not tok.isalpha():
            raise ParseError(f"non-word token {tok!r}")
        md = _max_dist(tok, limits)
        best: list[tuple[int, str]] = []
        if md > 0:
            dists = [(OSA.distance(tok, v, score_cutoff=md), v) for v in vocab]
            dists = [(d, v) for d, v in dists if d <= md]
            if dists:
                dmin = min(d for d, _ in dists)
                best = [(d, v) for d, v in dists if d == dmin]
        meanings = {VOCAB[v] for _, v in best}
        if len(meanings) == 1:
            d, v = best[0]
            out.append(VOCAB[v])
            corrections.append({"from": tok, "to": VOCAB[v], "edit_distance": d, "max_allowed": md})
            continue
        if len(meanings) > 1:
            raise ParseError(f"ambiguous token {tok!r} (could be {sorted(meanings)})")
        # concatenation, e.g. "twentyfive" -> "twenty five"
        split = next(((tok[:i], tok[i:]) for i in range(2, len(tok) - 1) if tok[:i] in VOCAB and tok[i:] in VOCAB), None)
        if split:
            out.extend(VOCAB[s] for s in split)
            corrections.append({"from": tok, "to": " ".join(VOCAB[s] for s in split), "edit_distance": 0, "split": True})
            continue
        raise ParseError(f"unknown token {tok!r} (no vocabulary word within edit distance {md})")
    return out, corrections


NUMBER_WORDS = set(UNITS) | set(TENS) | {"hundred", "thousand", "lakh", "crore"}


def _soft_canon(tok: str, limits: dict[str, int]) -> str | None:
    """Canonical vocab word for a token if it is in / unambiguously near the vocabulary, else None (never raises)."""
    try:
        return correct_tokens([tok], limits)[0][0]
    except ParseError:
        return None


def trim_at_anchors(raw_tokens: list[str], limits: dict[str, int]) -> tuple[list[str], list[str]]:
    """Drop recogniser junk outside the amount using structural anchors.

    * prefix before the first 'rupees'/'rs'/'inr' is dropped ONLY if it contains no number word;
    * suffix after the last 'only' is dropped ONLY if it contains no number word.
    """
    notes: list[str] = []
    canon = [_soft_canon(t, limits) for t in raw_tokens]
    starts = [i for i, c in enumerate(canon) if c in ("rupees", "rupee", "rs", "inr")]
    if starts and starts[0] > 0 and not any(c in NUMBER_WORDS for c in canon[:starts[0]]):
        notes.append(f"dropped prefix before 'rupees': {raw_tokens[:starts[0]]}")
        raw_tokens, canon = raw_tokens[starts[0]:], canon[starts[0]:]
    ends = [i for i, c in enumerate(canon) if c == "only"]
    if ends and ends[-1] < len(raw_tokens) - 1 and not any(c in NUMBER_WORDS or c == "paise" for c in canon[ends[-1] + 1:]):
        notes.append(f"dropped suffix after 'only': {raw_tokens[ends[-1] + 1:]}")
        raw_tokens = raw_tokens[:ends[-1] + 1]
    return raw_tokens, notes


def _below_100(toks: list[str]) -> int:
    if len(toks) == 1:
        if toks[0] in UNITS:
            return UNITS[toks[0]]
        if toks[0] in TENS:
            return TENS[toks[0]]
    if len(toks) == 2 and toks[0] in TENS and toks[1] in UNITS and 1 <= UNITS[toks[1]] <= 9:
        return TENS[toks[0]] + UNITS[toks[1]]
    raise ParseError(f"not a number below 100: {' '.join(toks) or '<empty>'}")


def _below_1000(toks: list[str], notes: list[str], allow_implicit_one: bool) -> int:
    if not toks:
        raise ParseError("empty number group")
    if toks[0] == AND or toks[-1] == AND:
        raise ParseError("misplaced 'and'")
    if toks.count("hundred") > 1:
        raise ParseError("repeated 'hundred'")
    if "hundred" in toks:
        i = toks.index("hundred")
        head, rest = toks[:i], toks[i + 1:]
        if not head:
            if not allow_implicit_one:
                raise ParseError("'hundred' without a count")
            h = 1
            notes.append("implicit 'one' before 'hundred'")
        else:
            h = _below_100(head)
            if not 1 <= h <= 9:
                raise ParseError(f"hundreds count {h} out of range 1-9")
        if rest and rest[0] == AND:
            rest = rest[1:]
        return h * 100 + (_below_100(rest) if rest else 0)
    if AND in toks:
        raise ParseError("misplaced 'and'")
    return _below_100(toks)


def parse_rupees(toks: list[str], notes: list[str]) -> int:
    total = 0
    first = True
    for word, mult, max_count in (("crore", 10**7, 999), ("lakh", 10**5, 99), ("thousand", 1000, 99)):
        if word not in toks:
            continue
        if toks.count(word) > 1:
            raise ParseError(f"repeated '{word}'")
        i = toks.index(word)
        head, toks = toks[:i], toks[i + 1:]
        if head and head[0] == AND:
            if first:
                raise ParseError("amount starts with 'and'")
            head = head[1:]
        if not head:
            if not first:
                raise ParseError(f"'{word}' without a count")
            count = 1
            notes.append(f"implicit 'one' before '{word}'")
        else:
            count = _below_1000(head, notes, allow_implicit_one=False) if word == "crore" else _below_100(head)
        if not 1 <= count <= max_count:
            raise ParseError(f"{word} count {count} out of range 1-{max_count}")
        total += count * mult
        first = False
        if toks and toks[0] == AND:
            toks = toks[1:]
            if not toks:
                raise ParseError("trailing 'and'")
    if toks:
        total += _below_1000(toks, notes, allow_implicit_one=first)
    return total


def _split_paise(toks: list[str]) -> tuple[list[str], list[str]]:
    """Return (rupee tokens, paise tokens)."""
    idx = [i for i, t in enumerate(toks) if t == "paise"]
    if not idx:
        return toks, []
    if len(idx) > 1:
        raise ParseError("repeated 'paise'")
    p = idx[0]
    if p < len(toks) - 1:  # "... and paise fifty"
        rupees, paise = toks[:p], toks[p + 1:]
        if rupees and rupees[-1] == AND:
            rupees = rupees[:-1]
        elif rupees:
            raise ParseError("'paise' must be introduced by 'and'/'&' after the rupee amount")
        return rupees, paise
    head = toks[:p]  # "... and fifty paise"
    if AND in head:
        j = len(head) - 1 - head[::-1].index(AND)
        return head[:j], head[j + 1:]
    for k in (2, 1):  # no 'and': longest valid suffix is the paise amount
        if len(head) >= k:
            try:
                _below_100(head[-k:])
                return head[:-k], head[-k:]
            except ParseError:
                continue
    raise ParseError("cannot locate paise amount")


def parse_amount_words(text: str, limits: dict[str, int] | None = None) -> WordsParse:
    """Parse amount-in-words text to integer paise. Never raises; failures carry a reason."""
    limits = limits or {"short": 0, "medium": 1, "long": 2}
    raw_tokens = tokenize(text or "")
    corrections: list[dict] = []
    notes: list[str] = []
    try:
        if not raw_tokens:
            raise ParseError("empty text")
        raw_tokens, trim_notes = trim_at_anchors(raw_tokens, limits)
        notes.extend(trim_notes)
        toks, corrections = correct_tokens(raw_tokens, limits)
        toks = [t for t in toks if t not in FILLERS]
        if not toks:
            raise ParseError("no number words")
        rupee_toks, paise_toks = _split_paise(toks)
        rupees = parse_rupees(rupee_toks, notes) if rupee_toks else 0
        paise = 0
        if paise_toks:
            paise = _below_100(paise_toks)
            if not 1 <= paise <= 99:
                raise ParseError(f"paise {paise} out of range 1-99")
        amount = rupees * 100 + paise
        if amount <= 0:
            raise ParseError("zero amount")
        return WordsParse(ok=True, amount_paise=amount, tokens=toks, corrections=corrections, notes=notes)
    except ParseError as exc:
        return WordsParse(ok=False, reason=str(exc), tokens=raw_tokens, corrections=corrections, notes=notes)


def read_amount_words(candidates: list[Candidate], thresholds: Thresholds, model_ids: list[str] | None = None,
                      limits: dict[str, int] | None = None, provenance: list[dict] | None = None) -> ReadResult:
    """Parse every recogniser candidate; parse failures are disqualified; best model score wins."""
    steps = list(provenance or [])
    parsed: list[Candidate] = []
    for rank, c in enumerate(candidates):
        p = parse_amount_words(c.text, limits)
        c.parsed = p.amount_paise
        c.parse_error = p.reason
        c.meta.update({"rank": rank, "corrections": p.corrections, "notes": p.notes})
        if p.ok:
            parsed.append(c)
    steps.append({"step": "amount_words.parse_candidates", "n": len(candidates), "n_parsed": len(parsed)})
    result = ReadResult(field="amount_words", state="uncertain", candidates=candidates, model_ids=model_ids or [],
                        provenance=steps)
    if not candidates:
        result.state = "not_detected"
        result.reasons.append("recogniser returned no candidates")
        return result
    if not parsed:
        result.raw_text = candidates[0].text
        result.reasons.append(f"no candidate parsed; top-1 error: {candidates[0].parse_error}")
        return finalize(result, thresholds)
    best = max(parsed, key=lambda c: c.score if c.score is not None else -1.0)
    result.raw_text = best.text
    result.value_normalised = best.parsed
    result.confidence = best.score
    rank = int(best.meta["rank"])  # type: ignore[arg-type]
    if rank > 0:
        result.reasons.append(f"top-1 failed to parse ({candidates[0].parse_error}); chose candidate rank {rank}")
    if best.meta.get("corrections"):
        result.reasons.append(f"{len(best.meta['corrections'])} fuzzy token correction(s) applied")  # type: ignore[arg-type]
    others = sorted({c.parsed for c in parsed if c.parsed != best.parsed})  # type: ignore[type-var]
    if others:
        result.reasons.append(f"other candidates parse to different amounts: {others[:4]}")
    result.provenance.append({"step": "amount_words.select", "chosen_rank": rank,
                              "corrections": best.meta.get("corrections"), "notes": best.meta.get("notes")})
    return finalize(result, thresholds)

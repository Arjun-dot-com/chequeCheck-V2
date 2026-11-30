"""Field-constrained TrOCR decoding (a second, independent reading path for closed-vocabulary fields).

TrOCR-handwritten decodes from an open English vocabulary, so on cheque fields with a tiny language
(amount in words, amount in figures, date) it drifts into English ("The Republican Party") or misreads the
"/-" terminator as digits/letters ("10,000ly", "90,00024"). Here beam search is restricted, token by token,
to strings that are valid PREFIXES of the field's language:

* ``words``   : a sequence of Indian number words / fillers (one, ..., ninety, hundred, thousand, lakh, crore,
                rupees, only, and, paise) - the vocabulary is the parser's vocabulary, nothing cheque-specific;
* ``figures`` : digits and commas, an optional ".dd", an optional "/-" or "/=" terminator;
* ``digits``  : digits with optional "/", "-", "." separators (dates).

Honesty properties:
* the score of a constrained candidate is the model's own sequence probability (disallowed tokens are masked to
  -inf; nothing is renormalised), so it is never inflated by the constraint;
* the constraint can only choose AMONG what the model itself proposes - it cannot add evidence, so its results
  are recorded as a separate reading path (``meta.source = "constrained:<kind>"``), never as a replacement for
  the unconstrained reading, and callers must not mark them confident on thresholds calibrated for the
  unconstrained path.
"""

from __future__ import annotations

import re

from .amount_words import AND, FILLERS, PAISE_WORDS, SCALE_CANON, TENS, UNITS

WORD_VOCAB: tuple[str, ...] = tuple(sorted(set(UNITS) - {"zero"} | set(TENS) | set(SCALE_CANON) - {"lakh's"}
                                           | FILLERS | PAISE_WORDS | {AND}))
_FIG_PREFIX = re.compile(r"^\d[\d,]*(\.\d{0,2})?(/[-=]?)?$|^$")
_FIG_COMPLETE = re.compile(r"^\d[\d,]*\d(\.\d{1,2})?(/[-=])?$|^\d(\.\d{1,2})?(/[-=])?$")
_DIG_PREFIX = re.compile(r"^[\d/.\-]{0,12}$")
_DIG_COMPLETE = re.compile(r"^\d[\d/.\-]{5,11}\d$")


def _word_prefix_ok(text: str) -> bool:
    words = text.lower().split(" ")
    if any(w == "" for w in words[:-1]):  # double space
        return False
    if any(w not in WORD_VOCAB for w in words[:-1]):
        return False
    last = words[-1]
    return last == "" or any(v.startswith(last) for v in WORD_VOCAB)


def _word_complete(text: str) -> bool:
    words = text.lower().split()
    return bool(words) and all(w in WORD_VOCAB for w in words) and not text.endswith(" ")


_NO_FUZZ = {"short": 0, "medium": 0, "long": 0}
_COMPLETIONS: tuple[tuple[str, ...], ...] = ((), ("one",), ("hundred",), ("thousand",), ("lakh",), ("crore",),
                                             ("one", "thousand"), ("one", "lakh"), ("only",))
_gram_cache: dict[tuple[str, ...], bool] = {}


def _grammar_words_ok(words: tuple[str, ...]) -> bool:
    """True if these COMPLETE words can be extended to a valid amount phrase (checked with the strict parser,
    fuzzy correction off - the grammar lives in one place: readers/amount_words.py)."""
    if words in _gram_cache:
        return _gram_cache[words]
    from .amount_words import parse_amount_words

    rup = ("rupees", "rupee", "rs", "inr")
    # positional filler rules (the parser itself ignores fillers anywhere): "only" ends the phrase; a currency
    # word is either the first word or follows the number and is then followed only by "only"
    if "only" in words[:-1] or any(w in rup and 0 < i < len(words) - 1 and words[i + 1] not in ("only",)
                                   for i, w in enumerate(words)) or sum(w in rup for w in words) > 1 \
            or (words and words[0] in ("only", "and")):
        _gram_cache[words] = False
        return False
    ok = not words or all(w in rup for w in words) or any(
        parse_amount_words(" ".join(words + c), _NO_FUZZ).ok for c in _COMPLETIONS)
    _gram_cache[words] = ok
    return ok


def _amount_prefix_ok(text: str) -> bool:
    if not _word_prefix_ok(text):
        return False
    words = text.lower().split(" ")
    done = tuple(words[:-1])
    if words[-1] and "only" in done:  # nothing may follow "only"
        return False
    return _grammar_words_ok(done)


def _amount_complete(text: str) -> bool:
    if not _word_complete(text):
        return False
    from .amount_words import parse_amount_words

    words = tuple(text.lower().split())
    return _grammar_words_ok(words[:-1]) and "only" not in words[:-1] and parse_amount_words(" ".join(words), _NO_FUZZ).ok


_NAME_PREFIX = re.compile(r"^[A-Za-z][A-Za-z.]*( [A-Za-z.]+)*( )?$|^$")
_NAME_COMPLETE = re.compile(r"^[A-Za-z][A-Za-z.]*( [A-Za-z.]+)*$")

KINDS = {
    # payee: open vocabulary - only the CHARACTER CLASS is constrained (letters, '.', single spaces); any name
    # can still be produced, nothing is matched against a list
    "name": (lambda t: bool(_NAME_PREFIX.match(t)), lambda t: bool(_NAME_COMPLETE.match(t)) and any(ch.isalpha() for ch in t),
             re.compile(r"^ ?[A-Za-z.]+$|^ $")),
    "words": (_word_prefix_ok, _word_complete, re.compile(r"^ ?[A-Za-z]+$|^ $")),
    "amount": (_amount_prefix_ok, _amount_complete, re.compile(r"^ ?[A-Za-z]+$|^ $")),
    "figures": (lambda t: bool(_FIG_PREFIX.match(t)), lambda t: bool(_FIG_COMPLETE.match(t)), re.compile(r"^[\d,./=\-]+$")),
    "digits": (lambda t: bool(_DIG_PREFIX.match(t)), lambda t: bool(_DIG_COMPLETE.match(t)), re.compile(r"^[\d/.\-]+$")),
}


_TABLES: dict[tuple[int, str], tuple[tuple[int, str], ...]] = {}


def _token_table(tokenizer, kind: str) -> tuple[tuple[int, str], ...]:  # noqa: ANN001
    """(token_id, decoded_text) for every vocabulary token that could ever appear in this field's language."""
    key = (id(tokenizer), kind)
    if key not in _TABLES:
        shape = KINDS[kind][2]
        out = []
        for i in range(len(tokenizer)):
            s = tokenizer.decode([i], skip_special_tokens=True, clean_up_tokenization_spaces=False)
            if not s or not shape.match(s):
                continue
            if kind in ("words", "amount"):  # a word piece must occur inside some vocabulary word (cuts ~30k tokens to a few hundred)
                core = s.strip(" ").lower()
                if core and not any(core in v for v in WORD_VOCAB):
                    continue
            out.append((i, s))
        _TABLES[key] = tuple(out)
    return _TABLES[key]


def make_prefix_fn(tokenizer, kind: str, prompt_len: int = 1):  # noqa: ANN001, ANN201
    """``prefix_allowed_tokens_fn`` for ``model.generate``: only tokens keeping the text a valid prefix,
    EOS only when the text so far is a complete string of the language."""
    prefix_ok, complete, _ = KINDS[kind]
    table = _token_table(tokenizer, kind)
    eos = tokenizer.eos_token_id
    cache: dict[str, list[int]] = {}

    def fn(_batch_id: int, input_ids) -> list[int]:  # noqa: ANN001
        ids = input_ids[prompt_len:].tolist()
        text = tokenizer.decode(ids, skip_special_tokens=True, clean_up_tokenization_spaces=False)
        if text in cache:
            return cache[text]
        stripped = text.lstrip(" ")
        allowed = []
        for i, s in table:
            nxt = (stripped + s).lstrip(" ") if not stripped else stripped + s
            if prefix_ok(nxt):
                allowed.append(i)
        if stripped and complete(stripped):
            allowed.append(eos)
        if not allowed:  # dead end: let the beam finish (it will fail to parse and be discarded downstream)
            allowed = [eos]
        cache[text] = allowed
        return allowed

    return fn

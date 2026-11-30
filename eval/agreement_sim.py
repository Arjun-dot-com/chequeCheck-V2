"""Offline simulation of words<->figures agreement selection on saved ocr_fields output (dev decisions only)."""
import json
import sys

d = json.load(open(sys.argv[1]))["items"]
W_ALL = ["raw/free", "raw/constrained", "clean/constrained", "pen/free", "joined-raw/grammar", "joined-clean/grammar"]
F_ALL = ["raw/free", "raw/constrained", "seg-erase/free", "seg-erase/constrained", "seg/digit_cnn"]
CONFIGS = {
    "baseline (raw/free x raw/free)": (["raw/free"], ["raw/free"]),
    "words best-2 x figs seg-erase": (["raw/free", "clean/constrained"], ["seg-erase/free", "seg-erase/constrained"]),
    "words best-2 x figs seg-erase+raw": (["raw/free", "clean/constrained"], ["seg-erase/free", "seg-erase/constrained", "raw/free"]),
    "PRODUCTION: words raw/clean-c/pen x figs raw/seg-erase x2": (["raw/free", "clean/constrained", "pen/free"], ["raw/free", "seg-erase/free", "seg-erase/constrained"]),
    "words all x figs all": (W_ALL, F_ALL),
}
n = len(d["amount_words"]["raw/free"])
for name, (wv, fv) in CONFIGS.items():
    right = wrong = none = multi = 0
    for i in range(n):
        gt = d["amount_words"]["raw/free"][i]["gt"]
        wvals = {p for v in wv for _, _, p in d["amount_words"][v][i]["cands"] if p is not None}
        fvals = {p for v in fv for _, _, p in d["amount_figures"][v][i]["cands"] if p is not None}
        both = wvals & fvals
        if not both:
            none += 1
        elif len(both) > 1:
            multi += 1
        elif both == {gt}:
            right += 1
        else:
            wrong += 1
    print(f"{name:40} agree-correct {right:2}/{n}  agree-WRONG {wrong}  ambiguous {multi}  no-agreement {none}")

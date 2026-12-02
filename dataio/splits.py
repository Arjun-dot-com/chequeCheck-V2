"""Leakage-controlled splits (Phase 6). One rule per dataset, versioned and frozen to a file so a split never drifts.

    python -m dataio.splits --freeze      # write datasets/idrbt/splits/idrbt-split-v2.json (refuses to change an existing file)
    python -m dataio.splits --check       # recompute and compare with the frozen file

* CTS-2010 synthetic: the generator's own train / val / test. The test split uses a DISJOINT handwriting-font pool
  (data/synth/v1/manifest.json font_pools), i.e. it is "writer"-disjoint by construction.
* CTS-2010 printouts: split by writer - writer 1 = dev, writer 2 = test.
* IDRBT v2: every cheque carries TWO writers (original + alteration). Writers 6 and 7 are held out in BOTH roles:
  any cheque on which writer 6 or 7 wrote anything is test; all others are train. No held-out writer's handwriting is
  ever seen in training. (v1, Phase 5, held writers 6/7 out only as the original writer, so their alteration text
  leaked into 7 train cheques - fixed here.) Canara, ICICI and Syndicate each have one original writer for every leaf,
  so a fully writer-disjoint split is impossible for those layouts; their test cheques are those with a held-out
  alteration writer (2 + 2 + 1). Per-bank IDRBT results for those three banks are therefore tiny and are reported as such.
  Train = 62 cheques, test = 50 cheques (Axis 45, Canara 2, ICICI 2, Syndicate 1).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IDRBT_LABELS = REPO / "datasets" / "idrbt" / "annotations" / "labels.csv"
IDRBT_SPLIT_DIR = REPO / "datasets" / "idrbt" / "splits"
IDRBT_SPLIT_VERSION = "idrbt-split-v2"
IDRBT_HELD_OUT_WRITERS = frozenset({"6", "7"})
PRINTOUT_SPLITS = {"1": "dev", "2": "test"}


def idrbt_rule(rows: list[dict]) -> dict[str, str]:
    """image_file -> split, by the v2 writer hold-out rule."""
    return {r["image_file"]: ("test" if {r["writer1_id"], r["writer2_id"]} & IDRBT_HELD_OUT_WRITERS else "train") for r in rows}


def _idrbt_rows() -> list[dict]:
    return sorted(csv.DictReader(open(IDRBT_LABELS, encoding="utf-8")), key=lambda r: r["cheque_no"])


def idrbt_split_file() -> Path:
    return IDRBT_SPLIT_DIR / f"{IDRBT_SPLIT_VERSION}.json"


def idrbt_assignment() -> dict[str, str]:
    """Frozen assignment if present (and verified against the rule), else the rule itself."""
    computed = idrbt_rule(_idrbt_rows())
    p = idrbt_split_file()
    if p.is_file():
        frozen = json.loads(p.read_text(encoding="utf-8"))["assignment"]
        if frozen != computed:
            raise RuntimeError(f"{p} differs from the split rule - labels.csv changed? Investigate before training/evaluating.")
        return frozen
    return computed


def freeze() -> Path:
    p = idrbt_split_file()
    a = idrbt_rule(_idrbt_rows())
    if p.is_file():
        if json.loads(p.read_text(encoding="utf-8"))["assignment"] != a:
            raise RuntimeError(f"refusing to overwrite {p} with a different assignment; bump the split version instead")
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest()[:12]
    p.write_text(json.dumps({"version": IDRBT_SPLIT_VERSION, "rule": "writers 6 and 7 held out in both roles",
                             "sha256_12": digest, "assignment": a}, indent=1), encoding="utf-8")
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.freeze:
        print("frozen:", freeze())
    if a.check or not a.freeze:
        asg = idrbt_assignment()
        from collections import Counter

        print(IDRBT_SPLIT_VERSION, dict(Counter(asg.values())), "OK")


if __name__ == "__main__":
    main()

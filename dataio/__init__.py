"""Unified dataset access for ChequeCheck V2 (Phase 6).

    from dataio import load
    for s in load("idrbt", split="train"): ...

Datasets keep their own files and schemas; loaders map each to the common ``Sample`` without merging the sources.
Runtime code (api/, core/, cv_core/, validation/) must NEVER import this package: ground truth is for training and
evaluation only, never a lookup at inference time (enforced by tests/test_phase6_data.py).
"""

from __future__ import annotations

from typing import Any

__all__ = ["DATASETS", "BoxLabel", "FieldTruth", "Provenance", "Sample", "load", "load_all"]


def __getattr__(name: str) -> Any:  # lazy, so `python -m dataio.<module>` does not pre-import its own module
    if name in ("DATASETS", "load", "load_all"):
        from dataio import loaders

        return getattr(loaders, name)
    if name in ("BoxLabel", "FieldTruth", "Provenance", "Sample"):
        from dataio import schema

        return getattr(schema, name)
    raise AttributeError(name)

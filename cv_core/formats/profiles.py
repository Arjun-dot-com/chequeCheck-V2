"""Template-fallback profile per cheque format (Phase 3). The CTS-2010 path keeps the detector's own default."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from cv_core.field_detector import TemplateProfile

PROFILES = Path(__file__).resolve().parents[2] / "config" / "profiles"

# Unknown layout: no template fallback at all - fields come only from detector boxes ("safe general detection").
DETECTOR_ONLY = TemplateProfile(version="profile-detector-only-1.0.0", regions={})


@lru_cache(maxsize=4)
def _load(name: str) -> TemplateProfile:
    return TemplateProfile.load(PROFILES / f"{name}.yaml")


def profile_for(fmt: str) -> TemplateProfile | None:
    """None = use the detector's default (CTS-2010) profile, i.e. the unchanged original path."""
    if fmt == "cts2010_synthetic":
        return None
    if fmt == "idrbt":
        return _load("idrbt")
    return DETECTOR_ONLY

"""V1 Siamese-network signature check (legacy). V2 uses cv_core.signature.verifier + SG-01."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch

from .snn_model import SNNVerifier


DEFAULT_SNN_MODEL_PATH = (
    Path(__file__).resolve().parent / "models" / "snn" / "best.pt"
)


class FraudChecker:
    """Apply one shared SNN verifier to signatures and cursive word crops.

    The verifier is constructed once and reused by both public checks. This is
    the dual-purpose SNN design: signature and amount comparisons use identical
    learned features while supplying task-specific image pairs.
    """

    def __init__(
        self,
        model_path: str | Path = DEFAULT_SNN_MODEL_PATH,
        distance_threshold: float = 0.5,
        device: str | torch.device | None = None,
    ) -> None:
        """Load the shared SNN verifier for fraud-related comparisons.

        Args:
            model_path: Path to trained Siamese-network weights.
            distance_threshold: Maximum embedding distance considered a match.
            device: Optional explicit PyTorch device. The verifier dynamically
                chooses CUDA or CPU when this argument is omitted.
        """
        self.snn_verifier = SNNVerifier(
            model_path=model_path,
            threshold=distance_threshold,
            device=device,
        )

    @staticmethod
    def _is_degenerate(crop: np.ndarray | None) -> bool:
        """Return whether a crop is missing, invalid, or has no pixels."""
        return not isinstance(crop, np.ndarray) or crop.size == 0

    # Fix sprint: the dead V1 method check_signature_authenticity was removed. V2 signature checks live in
    # cv_core/signature/verifier.py + core/signature_check.py (SG-01), which report similarity bands only.
    # V2 Phase 5: the V1 amount-matching use of the SNN (spot_cursive_amount) was removed.
    # Amount consistency is checked by EX-01 (words == figures) and AC-05 (Positive Pay).

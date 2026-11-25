# Signature verifier — sig_20261125_192107_cedar

Data: cedar — writer-independent split (writers train/val/test: 33/11/11). Thresholds chosen on validation signers; all numbers below are on the TEST signers only.

- **EER 0.218** (threshold 0.625), ROC AUC 0.850; EER by impostor type: {'skilled_forgery': 0.2136, 'other_writer': 0.2205}
- **t_low = 0.0417** (accept at/below): test FAR 0.001, FRR 0.986
- **t_high = 1.3869** (reject above): test FAR 0.657, FRR 0.026
- band shares — genuine: {'match': 0.0136, 'uncertain': 0.9602, 'mismatch': 0.0261, 'n': 880}; skilled forgeries: {'match': 0.0, 'uncertain': 0.6591, 'mismatch': 0.3409, 'n': 440}; other writers: {'match': 0.0023, 'uncertain': 0.6523, 'mismatch': 0.3455, 'n': 440}
- training: best epoch 16, 2.9 min, VRAM peak 543.0 MB

This is a visual-similarity model measured on a public dataset. It is not a forensic or legal
signature examination; performance on cheque crops from other pens/scanners may differ.

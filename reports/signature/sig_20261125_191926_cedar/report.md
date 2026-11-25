# Signature verifier — sig_20261125_191926_cedar

Data: cedar — writer-independent split (writers train/val/test: 36/8/11). Thresholds chosen on validation signers; all numbers below are on the TEST signers only.

- **EER 0.253** (threshold 0.269), ROC AUC 0.828; EER by impostor type: {'skilled_forgery': 0.2023, 'other_writer': 0.2864}
- **t_low = 0.0229** (accept at/below): test FAR 0.008, FRR 0.950
- **t_high = 0.6163** (reject above): test FAR 0.552, FRR 0.018
- band shares — genuine: {'match': 0.05, 'uncertain': 0.9318, 'mismatch': 0.0182, 'n': 880}; skilled forgeries: {'match': 0.0091, 'uncertain': 0.4614, 'mismatch': 0.5295, 'n': 440}; other writers: {'match': 0.0068, 'uncertain': 0.6273, 'mismatch': 0.3659, 'n': 440}
- training: best epoch 5, 1.1 min, VRAM peak 543.0 MB

This is a visual-similarity model measured on a public dataset. It is not a forensic or legal
signature examination; performance on cheque crops from other pens/scanners may differ.

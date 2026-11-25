# Getting the public signature datasets (Phase 5)

Datasets are never committed (`data/` is gitignored). The loader (`cv_core/signature/data.py`)
recognises both layouts below under `data/signatures/` (paths set in `config/signature.yaml`).

## 1. CEDAR (used for the current model)

* Source: University at Buffalo CEDAR — `http://www.cedar.buffalo.edu/NIJ/data/signatures.rar`
  (≈ 242 MB RAR; 55 signers × 24 genuine + 24 skilled forgeries, PNG).
* PowerShell (Windows 10+ `tar` reads RAR via libarchive):

```powershell
New-Item -ItemType Directory -Force data/signatures/_dl, data/signatures/cedar | Out-Null
Invoke-WebRequest http://www.cedar.buffalo.edu/NIJ/data/signatures.rar -OutFile data/signatures/_dl/cedar_signatures.rar
tar -xf data/signatures/_dl/cedar_signatures.rar -C data/signatures/cedar
```

Expected layout:

```
data/signatures/cedar/signatures/full_org/original_<writer>_<n>.png
data/signatures/cedar/signatures/full_forg/forgeries_<writer>_<n>.png
```

If the URL is down, the same images are mirrored on Hugging Face as
`1aurent/individuality-of-handwriting` (licence listed as unknown — check terms first); export the
images into the layout above.

## 2. BHSig260 (Bengali + Hindi — recommended next, closer to Indian cheques)

No stable public direct download was found. It is distributed by its authors (Pal, Alaei, Pal,
Blumenstein, DAS 2016); request it from them / the ISI Kolkata page that hosts it, then place it as:

```
data/signatures/bhsig260/Bengali/<writer>/B-S-<writer>-G-<nn>.tif   (genuine)
data/signatures/bhsig260/Bengali/<writer>/B-S-<writer>-F-<nn>.tif   (forged)
data/signatures/bhsig260/Hindi/<writer>/H-S-<writer>-G-<nn>.tif
data/signatures/bhsig260/Hindi/<writer>/H-S-<writer>-F-<nn>.tif
```

Then retrain: `.\venv\Scripts\python.exe train_signature.py` — both datasets are combined with a
writer-independent split, a new registry entry is created, and `config/thresholds.yaml → signature`
is updated.

## Terms

Both datasets are for research use. Do not redistribute them, and do not commit them or any
model-derived images of them.

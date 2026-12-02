---
title: ChequeCheck V2 API
sdk: gradio
sdk_version: 4.44.1
python_version: "3.11"
app_file: hf_app.py
---

Backend API of ChequeCheck V2 (FastAPI, served by `hf_app.py`). The web application is deployed separately on Vercel
and reaches this API through same-origin rewrites.

Configure in **Settings → Variables and secrets** (never commit them):
* `CHEQUECHECK_JWT_SECRET` (secret, 64 hex characters).
* Optional `CHEQUECHECK_PASSWORD_BANK_ADMIN` etc., only while shared role accounts are used.
* `CHEQUECHECK_SHARED_ACCOUNTS=off` once individual users exist.

Enable **persistent storage** for an auditable deployment: without it, users, cheques and the audit log are lost
whenever the Space restarts, and `/health` says so.

This repository is generated from `deploy/hf_space/` and the runtime folders of the main ChequeCheck repository by
`scripts/sync_hf_space.py`. Do not edit the code here directly.

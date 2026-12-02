# Phase 10 — Final integration, production hardening and deployment verification

Date: 2026-12-03. The architecture is unchanged: frontend on **Vercel** (`cheque-check-v2.vercel.app`), backend on a
**Hugging Face Space** (`Arjun-Vijayakumar/chequecheck-v2-api`, Gradio SDK, ZeroGPU). No new provider was added and no
API contract was broken. Deployment guide: [DEPLOYMENT.md](DEPLOYMENT.md).

## 1. What the inspection found (before changes)

| # | Finding | Severity |
|---|---|---|
| F1 | The Space runs the **30 Nov** code. **None of Phases 1–9 is deployed:** no format identification, IDRBT support, format-aware rules, user accounts, Users tab or attribution. | high |
| F2 | `frontend/vercel.json` and the Vite dev proxy lack `/me`, `/users` and `/activity`. On Vercel they return Vercel's own 404, so the Users tab, profile and activity cannot work. **Verified live.** | high |
| F3 | The Space's SQLite database (users, cheques, **audit log**) and image store sit on the container's **ephemeral** disk. Every restart, rebuild or sleep would erase them, and nothing in the app said so. | high |
| F4 | A retried upload (cold start, timeout, dropped connection) could create a **second cheque and audit trail**. | medium |
| F5 | A cheque interrupted by a restart stayed "processing" forever. | medium |
| F6 | `/health` could echo a server **file path** (missing signature model). | low |
| F7 | `/docs` and `/openapi.json` are public on the live Space. | low |
| F8 | The Space pins FastAPI < 0.115 / Starlette < 0.39 for Gradio 4.44, but all development and tests used FastAPI 0.165 / Starlette 1.10. **Nothing had been tested on the deployed framework versions.** | medium |
| F9 | The Space runs inference **on CPU** (`hf_app.py` disables CUDA): minutes per cheque, not seconds. | info |
| F10 | The Space repo contains V1 detector artefacts; one (`args.yaml`) includes a local Windows path with the developer's user name. | low |
| — | Checked and fine: the deployed JS bundle has **no localhost URLs, no secrets, no direct Space URL** (relative API paths only); hash routing makes page refresh safe; CORS defaults to localhost only (no wildcard); upload type and size are validated on both client and server (10 MB, PNG/JPG/PDF, first page only); generic 500 messages; account numbers are masked in logs; roles are enforced server-side. | — |

## 2. Changes made

| File | Why |
|---|---|
| `frontend/vercel.json` | F2: rewrites for `/me`, `/me/:path*`, `/users`, `/users/:path*`, `/activity` |
| `frontend/vite.config.ts` | F2: the same paths in the dev proxy (plus `/healthz`, `/scan`); comment pointing to the coverage test |
| `frontend/src/api.ts` | F4: `Idempotency-Key` per selected file, reused by retries. Uploads retry **only** on network failure or 502/503/504 (4 tries, about a minute) and time out after 180 s. Clear "server is starting up" messages. Health type gains `storage`. |
| `frontend/src/components/cheque/UploadPanel.tsx` | Shows "the server is starting up — retrying … your cheque will only be submitted once", and "already received" when a retry matched an earlier upload |
| `frontend/src/pages/SystemPage.tsx` | F3: red warning while storage is ephemeral |
| `api/main.py` | F3: `CHEQUECHECK_DATA_DIR` / `CHEQUECHECK_STORAGE` and `storage` in `/health`. F4: idempotent `POST /cheques` (optional header, so the contract is unchanged; returns `duplicate`). F5: resume interrupted cheques at start-up. F7: `CHEQUECHECK_API_DOCS=off`. CORS: wildcards refused, `none` supported, `Idempotency-Key` allowed. |
| `core/orchestrator.py` | F4: `submit_once` (lock-guarded: concurrent retries still produce one cheque), `find_by_idempotency_key` (scoped to the uploader). F5: `resume_interrupted` (audited). |
| `core/db.py` | `cheque.idempotency_key` (nullable column; automatic forward-only migration) |
| `core/components.py` | F6: no exception text (paths) in component status; details go to the server log only |
| `deploy/hf_space/{hf_app.py, README.md, requirements.txt, packages.txt}` | **New source of truth for the Space.** CPU mode kept. `/data` persistent storage used when mounted, otherwise honestly reported as ephemeral. CORS `none`, docs off, JWT-secret warning, mock bank in the data dir. README pins Python 3.11. Requirements keep the Gradio pins. |
| `scripts/sync_hf_space.py` | Copies the runtime into a Space checkout (dry run by default; re-checks active-model sha256; refuses datasets, databases, images, `.env`; skips V1 artefacts; never runs git) |
| `eval/p10_cpu_check.py` | CPU-only (Space-mode) measurements on this machine |
| `tests/test_phase10_deploy.py` | 14 tests (§5) |
| `docs/DEPLOYMENT.md`, `README.md` | Deployment guide; README section |
| `core/components.py` (second fix) | Field crops were always written to `./data/store`, not to `CHEQUECHECK_DATA_DIR`. With persistent storage the DB would survive restarts but the crop files would not. Found while preparing the Space commit; fixed and tested. |
| `reports/idrbt/REPORT.md`, `tests/test_idrbt_inspect.py`, `scripts/manage_users.py` | **Real IDRBT payee names** had been copied into a Phase 2 example and a test fixture. Replaced with fictional names before publishing to GitHub (scan: 161 real names and 4 account numbers checked against every published file). |
| **Space repository** | Synced (no prune, as you chose), cleaned of stray caches and crops left by the local test run, `.gitignore` added, **committed and pushed** (`ed3cb8e`). |

## 3. Frontend deployment verification

| Check | Result | Evidence |
|---|---|---|
| Production build | PASS | `npm run build` (tsc + vite) succeeds |
| Build command / output dir | PASS | `npm run build` → `dist` (Vercel root `frontend`) |
| Routing / refresh | PASS (live) | `/` and `/#/users` → 200; hash routing needs no rewrites |
| API base URL → Space | PASS (live) | Vercel `/healthz` → 200 `{"status":"ok"}`; `/cheques`, `/health`, `/review-queue` → backend 401 |
| New API paths reachable | **FAIL (live), fixed in repo** | Vercel `/me`, `/users`, `/activity` → Vercel 404 until `vercel.json` is redeployed |
| No localhost / secrets / direct Space URL in production code | PASS (live bundle + repo test) | deployed `index-*.js` scanned; `test_frontend_has_no_localhost_urls_or_secrets` |
| Env variables | PASS | none needed; dev (`vite.config.ts`) and prod (`vercel.json`) targets are separate |
| Uploads on the deployed site | **NOT TESTED** | no logins or uploads on the live system (your choice; credentials are not mine to use) |
| Backend-unavailable messages | PASS (code + local) | 502/503/504/network messages and retries; live cold-start behaviour not exercised |

## 4. Backend deployment verification

| Check | Result | Evidence |
|---|---|---|
| Entry point / startup | PASS (inspection) | Gradio SDK → `hf_app.py` → `api.main:app` via uvicorn :7860 |
| Live liveness | PASS (live) | Space `/healthz` 200 in 0.85 s (it was awake) |
| Deployed code version | **OLD** (live) | Space `/me` → 404: Phase 8 is not deployed |
| Dependencies on the Space's versions | PASS | 56 API tests on FastAPI 0.114.2 / Starlette 0.38.6; the e2e test ran the backend on the same pins |
| Python version | PASS (local 3.11) | `python_version: "3.11"` now explicit in the Space README |
| Model availability | PASS (repo) | active weights in Space LFS (sha256 identical); the format index was added (LFS); TrOCR from the Hub at start |
| Missing optional models don't crash | PASS | Phase 3/5 behaviour plus a component-status test without paths |
| Temporary files | PASS | 0 left after the CPU run (uploads are in-memory; the legacy `/scan` deletes its temp files) |
| Persistent storage | **ACTION NEEDED** | not enabled on the Space as far as the repo shows; now detected and reported |
| Error responses | PASS | generic `{"detail": "internal error"}`, no paths or traces (test) |
| API docs | PASS (after push) | `/openapi.json` and `/docs` → 404 with docs off (local, Space bundle) |

## 5. Integration tests

**Local frontend + local backend** (production frontend build via `vite preview` with the same proxy paths →
backend **from the Space checkout**, FastAPI 0.114.2 / Starlette 0.38.6, CPU-only, CORS none, docs off, throwaway
data; real browser, headless Edge, fictional users; synthetic CTS-2010 test cheque):

| Step | Result |
|---|---|
| Backend reachable through the frontend proxy | PASS |
| API docs off | PASS (checked on the backend directly: 404; my first version of this check queried the frontend server, which answers every path with the app page) |
| Login as an individual uploader | PASS |
| Upload accepted; file transmitted through the proxy | PASS (0.5 s) |
| Processing finished; UI informed via live events | PASS (210 s on CPU) |
| Exactly one cheque created | PASS |
| Cheque page shows decision, format, uploader, fields | PASS |
| Lifecycle attributes the upload to the person | PASS |
| Users tab loads through the proxy and lists the people | PASS |
| System page warns that storage is ephemeral | PASS |
| No browser console errors | PASS |
| CORS preflight from an unknown origin | PASS (400, no allow-origin) |

**Deployed Vercel + deployed Space:** only the read-only checks in §3/§4. **Login, upload, processing, review and
the Users tab were NOT tested live.** The live backend is the old version, and no credentials were used.

**Automated suites:** full backend suite, 446 passed, including:
* `test_phase10_deploy.py`: proxy coverage of every API route, a single https backend, no localhost or secrets,
  idempotent and concurrent retries, keys scoped per user, CORS wildcard refusal and preflight, restart resume,
  error hygiene, component status without paths, storage status, docs switch, and sync guard-rails;
* plus the Phase 7–9 regression, attribution, role and audit suites.

## 6. Security issues found and fixed
* F2: the missing proxies would have broken the Users tab in production. This was functional, but it also left it
  untestable there.
* F4: duplicate submissions on retry would have created duplicate audit trails. Fixed: idempotency keys are scoped
  to the authenticated uploader, so one user's key can never return or reveal another user's cheque.
* F6: file-path disclosure in `/health`. Fixed.
* F7: public API schema. Fixed by a switch (off on the Space).
* CORS: wildcards are now refused even if configured; production default `none`.
* F10: the local path in the Space's V1 `args.yaml` is **still there**, because you chose no prune (see §8).
* Re-verified (Phase 8): identity comes from the signed token, re-loaded per request; no actor fields are accepted;
  the audit log is append-only (DB triggers plus hash chain); restart persistence; no secrets in the frontend.

## 7. Remaining bugs and limitations
* **CPU-only inference on the Space:** 1.7–3 minutes per cheque on this laptop's CPU, likely similar or slower on the
  Space, and queued one at a time (3 uploads → about 7 minutes for the last). Real fix: GPU hardware for the Space
  (not ZeroGPU's per-call GPU), or restructuring inference into `@spaces.GPU` calls. Neither was done: that is an
  infrastructure decision and a larger code change.
* **Ephemeral storage** until persistent storage is enabled. Users and the audit trail do not survive restarts.
* **Cold start:** after sleep, the first request waits for the container plus model loading (TrOCR is downloaded
  again without persistent storage). Uploads retry; other pages show the "starting up" message.
* **Live updates through the Vercel proxy:** the event stream reconnects up to 4 times; for very long CPU processing
  the page may show "Live updates stopped — open the cheque". Processing itself is unaffected. Not verified live.
* **Upload size through Vercel:** 10 MB is accepted by the app; Vercel's proxy limits for external rewrites were
  not verified live.
* Phase 9 findings stand (IDRBT figures template, handwriting accuracy, upside-down leaves), as do the Phase 8 items
  (shared accounts still enabled, no MFA or lockout).

## 8. Manual steps for you
1. **Review and push the Space** (`C:\Users\arjun\Desktop\chequecheck-v2-api`): `git status`, review the diff,
   `git add -A`, commit, `git push`. Recommended: first run
   `venv\Scripts\python scripts\sync_hf_space.py --space-dir C:\Users\arjun\Desktop\chequecheck-v2-api --apply --prune`
   to remove the 4 unused V1 files, including `args.yaml` with your local path.
2. **Space settings:** set the secret `CHEQUECHECK_JWT_SECRET` (64 hex characters). Keep `CHEQUECHECK_PASSWORD_BANK_ADMIN`
   only until named admins exist. **Enable persistent storage** for a real deployment.
3. **Redeploy Vercel** after the Space is up, so the new rewrites (`/me`, `/users`, `/activity`) go live.
4. Create named users (`scripts/manage_users.py` or the Users tab), then set `CHEQUECHECK_SHARED_ACCOUNTS=off`.
5. Run the live checklist below and keep the results.

## 9. Final deployment checklist
- [ ] Space pushed; build log shows Python 3.11, Gradio 4.44.1, FastAPI < 0.115; start-up log has no tracebacks.
- [ ] `https://arjun-vijayakumar-chequecheck-v2-api.hf.space/healthz` → 200; `/openapi.json` → 404.
- [ ] `https://cheque-check-v2.vercel.app/me` (signed out) → **401 JSON** (not Vercel's 404).
- [ ] Sign in on Vercel; the System page shows all components ready and storage **persistent** (or knowingly ephemeral).
- [ ] Upload a CTS-2010 cheque and an IDRBT-style cheque; both reach a decision; the format card shows the format.
- [ ] Upload a 9 MB image through Vercel (proxy size limit).
- [ ] Upload while the Space is asleep: the UI shows "starting up", retries, and **one** cheque appears in the list.
- [ ] Review → correct → propose → check with three different named users; the lifecycle and the Users tab show their names.
- [ ] Restart the Space; users and audit history remain (persistent storage); the audit chain still verifies on the System page.
- [ ] Space settings contain no secrets in plain variables; the repo and the Vercel project have no secrets.

Backend test suite: **446 passed** (2026-12-03, final run before publishing). Frontend: type-check and production build pass.


## 10. After deployment (live, read-only)
* **Space:** pushed `ed3cb8e`; rebuilt in under two minutes. `/healthz` 200; `/me`, `/users`, `/activity`, `/health` now
  **401** (the new code is live; before: `/me` 404). `/docs` 404.
* `/openapi.json` answers 200, but it is **Gradio's own schema** (title "FastAPI", Gradio paths such as `/user/`), not
  the ChequeCheck API: the API's schema is off.
* **CORS on the public Space URL:** any `Origin` is echoed (`access-control-allow-origin: <origin>`, even on
  `/healthz`). The header pattern matches neither our middleware (which answered 400 locally) nor Gradio's, so it is
  most likely added by **Hugging Face's proxy in front of the Space**, outside the application's control. Impact is
  low: the API uses bearer tokens held in the Vercel site's session storage, never cookies, so another site cannot
  make authenticated calls. Documented, not "fixed".
* **Vercel:** redeployed by pushing to GitHub `main` (the project deploys from GitHub). Live verification of logins,
  uploads and the new screens still needs a ChequeCheck test user, not hosting credentials.

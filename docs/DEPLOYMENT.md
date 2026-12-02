# ChequeCheck V2 — Deployment (Vercel frontend + Hugging Face Space backend)

## 1. Architecture

```
Browser ──HTTPS──▶ Vercel (cheque-check-v2.vercel.app)
                   ├─ static React build (frontend/dist), hash routes (#/...) → refresh-safe, no SPA rewrites needed
                   └─ rewrites (frontend/vercel.json): /auth, /cheques, /me, /users, /activity, /review-queue,
                      /checker-queue, /health, /healthz, /audit, /scan  ──server-side proxy──▶
                                         Hugging Face Space (Arjun-Vijayakumar/chequecheck-v2-api, Gradio SDK, ZeroGPU)
                                         hf_app.py → FastAPI api.main:app (+ Gradio page mounted at /)
                                         ├─ models: detector / digit CNN / signature (Git LFS in the Space repo),
                                         │          TrOCR handwritten + printed (downloaded from the HF Hub at start-up)
                                         ├─ SQLite DB + image store in CHEQUECHECK_DATA_DIR (/data/chequecheck when
                                         │   persistent storage is enabled; otherwise ephemeral ./data)
                                         └─ mock core bank on 127.0.0.1:8001 (fictional accounts, paying-bank mode)
```

* The browser only talks to Vercel. API calls use **relative paths** (`/cheques`, …), and Vercel forwards them to the
  Space. This keeps the app same-origin, so **no CORS is needed**, and the JWT never goes to a third-party origin from
  the browser.
* The frontend contains **no backend URL and no secrets**. The Space URL appears only in `frontend/vercel.json`.
  Vercel rewrites cannot read environment variables, so the URL must live there.
* Locally, the Vite dev server proxies the same paths to `http://127.0.0.1:8000` (`frontend/vite.config.ts`).
  **Development and production API targets are therefore configured separately, in those two files.**
* **Rule:** every new API path must be added to **both** lists. `tests/test_phase10_deploy.py` fails if one is missing.

## 2. Frontend (Vercel)

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Build command | `npm run build` (= `tsc -b && vite build`) |
| Output directory | `dist` |
| Install command | `npm ci` (or `npm install`) |
| Environment variables | **none required** (nothing secret may ever be given to the frontend) |
| Config | `frontend/vercel.json` (API rewrites) |

**Update the frontend independently:** change `frontend/` and push to the branch Vercel deploys, or run
`vercel --prod` from `frontend/`. Backend changes are not needed unless the API changes. If a new API path was added,
deploy the backend first.

**When the backend is asleep or unreachable**, the UI shows a clear message: "server is starting up or temporarily
unavailable" for 502/503/504, and "cannot reach the server" for network errors. Uploads retry automatically, up to
4 times over about a minute, with the **same `Idempotency-Key`**, so a retry can never create a second cheque.

## 3. Backend (Hugging Face Space)

**Source of truth:** this repository. `deploy/hf_space/` holds the Space README (SDK, Python 3.11, entry point),
`hf_app.py`, `requirements.txt` (Gradio-SDK pins: FastAPI < 0.115, Starlette < 0.39) and `packages.txt`. The runtime
packages are copied over by the sync script:

```
venv\Scripts\python scripts\sync_hf_space.py --space-dir C:\path\to\chequecheck-v2-api            # dry run
venv\Scripts\python scripts\sync_hf_space.py --space-dir C:\path\to\chequecheck-v2-api --apply    # copy
#   add --prune to delete files that no longer exist here (e.g. the unused V1 detector files)
cd C:\path\to\chequecheck-v2-api ; git status ; git add -A ; git commit -m "..." ; git push       # you push
```

What the script copies and refuses:
* **Copies only the runtime:** `api`, `core`, `cv_core` (minus V1 training artefacts), `validation`, `mock_bank`,
  `config`, `app.py`, the registry, the files of **active** models (sha256 re-checked), the MICR font and the
  mock-bank seed.
* **Refuses** `datasets/` (real IDRBT cheques), databases, stored images, `.env`, evaluation data, tests and the frontend.
* **Never runs git.** Committing and pushing is up to you.

**Start-up:** the Gradio SDK runs `python hf_app.py`, which:
* disables CUDA (ZeroGPU only lends a GPU inside `@spaces.GPU` calls, so the long-lived API models run on **CPU**);
* chooses the data directory;
* closes CORS and turns off the public API docs;
* seeds and starts the mock bank;
* mounts a small Gradio page;
* runs uvicorn on port 7860.

The FastAPI lifespan then loads every model, seeds shared role accounts (if their passwords are set), and **resumes
any cheque a restart interrupted**.

**Update the backend independently:** run the sync, then push the Space. The frontend does not need to change unless
the API contract changed.

### Space settings (Settings → Variables and secrets)
| Name | Kind | Purpose |
|---|---|---|
| `CHEQUECHECK_JWT_SECRET` | **secret** | 64 random hex characters. Without it every restart signs everyone out. |
| `CHEQUECHECK_PASSWORD_BANK_ADMIN` (and `_UPLOADER`, `_REVIEWER`, `_CHECKER`, `_AUDITOR`) | secret | Only while shared role accounts are used (bootstrap). |
| `CHEQUECHECK_SHARED_ACCOUNTS` | variable | `off` once individual users exist (Users tab). |
| `CHEQUECHECK_DATA_DIR` | variable | Optional. The default is `/data/chequecheck` when persistent storage is mounted, else `data`. |
| `CHEQUECHECK_STORAGE` | variable | Optional. Set by the wrapper (`persistent` / `ephemeral`) and shown in `/health` and on the System page. |
| `CHEQUECHECK_CORS` | variable | Default `none`. Set explicit origins only if a browser must call the Space directly. Wildcards are refused. |
| `CHEQUECHECK_API_DOCS` | variable | Default `off` on the Space. `on` publishes `/docs` and `/openapi.json`. |

**Storage:** a Space's disk is **ephemeral**. Without **persistent storage** (Space settings → Persistent storage,
mounted at `/data`), **users, cheques, images and the entire audit log are lost on every restart, rebuild or sleep**.
For anything beyond a demo, enable persistent storage. The System page shows a red warning while storage is ephemeral.

**Sleep and cold start:** an idle Space sleeps. The first request then waits for the container to start and all
models to load, and the Vercel proxy may answer 502/503/504 meanwhile. The UI retries uploads (same idempotency key)
and explains the delay.

**Model files:**
* Detector, digit CNN and signature weights are committed to the Space via Git LFS (`.gitattributes`).
* The format index (`models/formats/*.npz`) is LFS too.
* The TrOCR models (about 1.3 GB each) are downloaded from the Hugging Face Hub at every cold start. They are not
  cached across restarts without persistent storage.
* A missing **optional** model (signature, digit CNN, format index) degrades only its own checks:
  * a missing format index → every cheque goes to review;
  * a missing signature model → paying-mode cheques go to review.

  The detector and TrOCR are required.

**Datasets:** none are deployed. The IDRBT dataset contains real account numbers and names and must never be copied
to the Space. Only the MICR font and the synthetic mock-bank seed are needed at runtime.

## 4. Local development
```
venv\Scripts\python -m uvicorn app:app --port 8000          # API (+ serves frontend/dist at / if built)
venv\Scripts\python -m uvicorn mock_bank.app:app --port 8001 # mock bank (paying mode)
cd frontend ; npm run dev                                   # http://localhost:5173, proxies the API paths to :8000
```
Local `.env` (never committed; template `.env.example`): `CHEQUECHECK_JWT_SECRET`, `CHEQUECHECK_PASSWORD_*`,
`MOCK_BANK_URL`, `CHEQUECHECK_CORS`.

## 5. Troubleshooting
| Symptom | Likely cause | Fix |
|---|---|---|
| A page shows "That record could not be found" or the Users tab is empty on Vercel only | API path not in `frontend/vercel.json` (Vercel answers its own 404) | Add the rewrite, redeploy Vercel; the Phase 10 test catches this |
| "Server is starting up…" for a minute after idle | Space was asleep (cold start + model loading) | Wait; uploads retry automatically. Upgrade hardware or disable sleep for production |
| Everyone signed out after a restart | `CHEQUECHECK_JWT_SECRET` not set as a Space secret | Set it (64 hex characters) |
| Users and audit history gone after a restart | No persistent storage | Enable persistent storage (`/data`); the System page shows the state |
| Every cheque needs review with FM-01 "identifier not loaded" | Format index missing in the Space | Re-run the sync (the `.npz` is LFS: check `git lfs ls-files`) |
| Processing takes minutes per cheque | CPU-only inference on the Space (see §6) | Expected on CPU; a dedicated GPU Space would remove most of it |
| Space build fails on FastAPI / Starlette versions | Gradio 4.44 pins | Keep `deploy/hf_space/requirements.txt` pins (FastAPI < 0.115, Starlette < 0.39) |
| 413 "file too large" | Files over 10 MB are refused (client and server) | Scan at a lower resolution; the pipeline does not need more |

## 6. Measured behaviour (not Space hardware)
CPU-only mode, development laptop (Intel 12-thread, 15.7 GB RAM, Windows 11), CUDA disabled exactly as on the Space
(`reports/evaluation/cpu_mode.json`):

| Measure | Value |
|---|---|
| Model loading (all components) | 14.9 s (warm disk cache; a cold Space also downloads TrOCR first) |
| Upload request (POST /cheques) | 48–132 ms (returns as soon as the file is stored) |
| Upload → decision, one cheque | 103–182 s |
| Upload → decision, 6000-px / 1.6 MB image | 107 s |
| 3 simultaneous uploads | processed one at a time: 138 s, 279 s, 419 s |
| Peak process RAM | about 3.5 GB |
| Temporary files left behind | 0 |

Same machine with its GPU: about 5 s per cheque (Phase 9). **The Space's own CPU was not measured**, because no
live uploads were made. Expect minutes per cheque and a queue when several people upload at once.

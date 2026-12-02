"""Hugging Face Space entry point (Gradio SDK, ZeroGPU hardware) for the ChequeCheck V2 API.

Source of truth: deploy/hf_space/ in the main repository; copied into the Space repo by scripts/sync_hf_space.py.
Runs the SAME FastAPI app as local development (api.main:app). Gradio is mounted only to satisfy the Gradio SDK.

Deployment facts this wrapper handles:
* Inference runs on CPU. ZeroGPU allocates a GPU only inside @spaces.GPU functions, and the API's long-lived model
  objects cannot live there, so CUDA is disabled before torch is used.
* Storage: a Space's disk is EPHEMERAL unless persistent storage is enabled (mounted at /data). When /data is mounted
  and writable, the database (users, cheques, audit log) and the image store go there and /health reports
  "persistent". Otherwise they go to ./data and /health reports "EPHEMERAL", so nobody mistakes a demo for an
  auditable system.
* CORS: the Vercel frontend reaches this API through same-origin rewrites (a server-side proxy), so browsers never
  call the Space cross-origin. CORS stays closed ("none") unless CHEQUECHECK_CORS is set in the Space settings.
* Secrets (Space settings -> Variables and secrets, never in this repo): CHEQUECHECK_JWT_SECRET (64 hex characters;
  without it every restart signs everyone out), and the bootstrap passwords CHEQUECHECK_PASSWORD_BANK_ADMIN etc.
  only while shared role accounts are still in use.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""

import gradio as gr  # noqa: E402
import spaces  # noqa: E402  (ZeroGPU runtime; must be imported before torch initialises CUDA)
import torch  # noqa: E402
import uvicorn  # noqa: E402

torch.cuda.is_available = lambda: False  # ZeroGPU: CPU inference for the long-lived API models

log = logging.getLogger("hf_app")
persistent = Path("/data")
if not os.environ.get("CHEQUECHECK_DATA_DIR"):
    if persistent.is_dir() and os.access(persistent, os.W_OK):
        os.environ["CHEQUECHECK_DATA_DIR"] = str(persistent / "chequecheck")
        os.environ.setdefault("CHEQUECHECK_STORAGE", "persistent")
    else:
        os.environ["CHEQUECHECK_DATA_DIR"] = "data"
        os.environ.setdefault("CHEQUECHECK_STORAGE", "ephemeral")
        log.warning("no persistent storage mounted at /data: users, cheques and the audit log are lost on restart")
Path(os.environ["CHEQUECHECK_DATA_DIR"]).mkdir(parents=True, exist_ok=True)
os.environ.setdefault("CHEQUECHECK_CORS", "none")
os.environ.setdefault("CHEQUECHECK_API_DOCS", "off")  # no public /docs or /openapi.json
if len(os.environ.get("CHEQUECHECK_JWT_SECRET", "")) < 32:
    log.warning("CHEQUECHECK_JWT_SECRET is not set as a Space secret: sessions will not survive a restart")

from api.main import app  # noqa: E402

# Mock core bank (fictional accounts) for paying-bank mode, on localhost only.
bank_db = Path(os.environ.get("MOCK_BANK_DB") or Path(os.environ["CHEQUECHECK_DATA_DIR"]) / "mock_bank.db")
if not bank_db.exists():
    subprocess.run([sys.executable, "-m", "mock_bank.seed", "--seed-json", "data/synth/v1/bank_seed.json", "--db", str(bank_db)],
                   check=True)
os.environ.setdefault("MOCK_BANK_URL", "http://127.0.0.1:8001")
subprocess.Popen([sys.executable, "-m", "uvicorn", "mock_bank.app:app", "--host", "127.0.0.1", "--port", "8001"],
                 env={**os.environ, "MOCK_BANK_DB": str(bank_db)})


@spaces.GPU
def gpu_ping() -> str:
    return "ZeroGPU ready"


with gr.Blocks() as demo:
    gr.Markdown("# ChequeCheck V2 API\nThe API is running. Use the ChequeCheck web application to work with it.")
    gr.Button("Check GPU").click(gpu_ping, outputs=gr.Textbox(label="Status"))

gr.mount_gradio_app(app, demo, path="/")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))

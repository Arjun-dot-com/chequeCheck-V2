"""Run PaddleOCR (recognition only) over the crops of eval/printed_benchmark.py - executed in an ISOLATED venv so the
project's own dependencies are never touched:   <paddle-venv>\\python eval\\paddle_runner.py DIR
"""

import json
import sys
import time
from pathlib import Path

from paddleocr import PaddleOCR  # noqa: E402  (only available in the isolated venv)

d = Path(sys.argv[1])
items = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
ocr = PaddleOCR(use_angle_cls=False, lang="en", show_log=False, use_gpu=False)
out = []
t0 = time.perf_counter()
for x in items:
    res = ocr.ocr(str(d / x["crop"]), det=False, cls=False)  # recognition only: same crop as the other reader
    text = res[0][0][0] if res and res[0] else ""
    out.append({"crop": x["crop"], "text": text})
import paddleocr  # noqa: E402

(d / "results_paddle.json").write_text(json.dumps({"reader": f"paddleocr {paddleocr.__version__} (PP-OCR en, rec only, CPU)",
                                                   "sec_per_crop": (time.perf_counter() - t0) / len(items), "results": out}, indent=1),
                                       encoding="utf-8")
print("paddle done", len(out))

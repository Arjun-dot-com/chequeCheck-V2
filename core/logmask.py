"""Mask account-number-like digit runs in log records (keep the last 4 digits)."""

from __future__ import annotations

import logging
import re

_DIGITS = re.compile(r"(?<!\d)(\d{5,})(\d{4})(?!\d)")  # 9+ digit runs -> XXXXX1234


def mask(text: str) -> str:
    return _DIGITS.sub(lambda m: "X" * len(m.group(1)) + m.group(2), text)


class MaskAccountNumbers(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        record.msg, record.args = mask(msg), None
        return True


def install(logger_names: tuple[str, ...] = ("", "uvicorn", "uvicorn.access", "uvicorn.error")) -> None:
    f = MaskAccountNumbers()
    for name in logger_names:
        lg = logging.getLogger(name)
        if not any(isinstance(x, MaskAccountNumbers) for x in lg.filters):
            lg.addFilter(f)
        for h in lg.handlers:
            if not any(isinstance(x, MaskAccountNumbers) for x in h.filters):
                h.addFilter(f)

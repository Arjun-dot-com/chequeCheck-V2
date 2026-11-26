"""Mask account-number-like digit runs in log records (keep the last 4 digits).

The filter masks the message template and every string argument IN PLACE and keeps ``record.args``
as a tuple/dict: formatters such as uvicorn's AccessFormatter read ``record.args`` positionally, so
collapsing it to ``None`` breaks access logging (fixed in the fix sprint).
"""

from __future__ import annotations

import logging
import re

_DIGITS = re.compile(r"(?<!\d)(\d{5,})(\d{4})(?!\d)")  # 9+ digit runs -> XXXXX1234


def mask(text: str) -> str:
    return _DIGITS.sub(lambda m: "X" * len(m.group(1)) + m.group(2), text)


def _mask_arg(a: object) -> object:
    return mask(a) if isinstance(a, str) else a


class MaskAccountNumbers(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_mask_arg(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _mask_arg(v) for k, v in record.args.items()}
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

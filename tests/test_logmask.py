"""Account-number masking must work with uvicorn's REAL access-log formatter (no logging traceback)."""

from __future__ import annotations

import io
import logging

from uvicorn.logging import AccessFormatter, DefaultFormatter

from core.logmask import MaskAccountNumbers, mask


def _access_record(path: str) -> logging.LogRecord:
    # exactly how uvicorn's h11/httptools protocols emit an access log line
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1:5000", "GET", path, "1.1", 200), None)


def test_real_uvicorn_access_formatter_with_mask() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter('%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False))
    handler.addFilter(MaskAccountNumbers())
    errors: list[BaseException] = []
    handler.handleError = lambda record: errors.append(RuntimeError("logging error"))  # type: ignore[method-assign]
    handler.handle(_access_record("/accounts/123456789012/balance"))
    out = stream.getvalue()
    assert not errors, "the filter must not break uvicorn's AccessFormatter"
    assert "/accounts/XXXXXXXX9012/balance" in out and "123456789012" not in out
    assert "127.0.0.1:5000" in out and "200" in out


def test_default_formatter_and_plain_messages() -> None:
    stream = io.StringIO()
    h = logging.StreamHandler(stream)
    h.setFormatter(DefaultFormatter("%(levelprefix)s %(message)s", use_colors=False))
    h.addFilter(MaskAccountNumbers())
    h.handle(logging.LogRecord("x", logging.WARNING, __file__, 1, "account %s cheque %s", ("91506102562502", "000105"), None))
    h.handle(logging.LogRecord("x", logging.WARNING, __file__, 1, "no args 123456789012", None, None))
    out = stream.getvalue()
    assert "XXXXXXXXXX2502" in out and "000105" in out and "XXXXXXXX9012" in out
    assert mask("short 12345678") == "short 12345678"

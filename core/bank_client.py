"""HTTP client for the mock core bank (the main app talks to it ONLY through this).

Unreachable / timeout / 5xx -> BankAnswer(available=False, reason="component_unavailable: ...")
so account checks become not_checked. 404 -> found=False.
"""

from __future__ import annotations

import logging

import httpx

from validation.rules_base import BankAnswer

LOGGER = logging.getLogger(__name__)


class BankClient:
    def __init__(self, base_url: str, timeout_s: float = 2.0, transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=transport)

    def _get(self, path: str, params: dict | None = None) -> BankAnswer:
        try:
            r = self.client.get(path, params=params)
        except httpx.HTTPError as exc:
            LOGGER.warning("mock bank unavailable: %s", type(exc).__name__)
            return BankAnswer(available=False, found=False, reason=f"component_unavailable: mock bank ({type(exc).__name__})")
        if r.status_code == 404:
            return BankAnswer(available=True, found=False)
        if r.status_code >= 400:
            LOGGER.warning("mock bank error %s on %s", r.status_code, path)
            return BankAnswer(available=False, found=False, reason=f"component_unavailable: mock bank HTTP {r.status_code}")
        return BankAnswer(available=True, found=True, data=r.json() if isinstance(r.json(), dict) else {"items": r.json()})

    def ping(self) -> tuple[bool, str]:
        try:
            r = self.client.get("/health")
            return r.status_code == 200, f"HTTP {r.status_code}"
        except httpx.HTTPError as exc:
            return False, f"unreachable ({type(exc).__name__})"

    def account(self, number: str) -> BankAnswer:
        return self._get(f"/accounts/{number}")

    def cheque_status(self, number: str, cheque_no: str, exclude_ref: str | None = None) -> BankAnswer:
        return self._get(f"/accounts/{number}/cheques/{cheque_no}/status", {"exclude_ref": exclude_ref} if exclude_ref else None)

    def balance(self, number: str) -> BankAnswer:
        return self._get(f"/accounts/{number}/balance")

    def positive_pay(self, number: str, cheque_no: str) -> BankAnswer:
        return self._get(f"/positive-pay/{number}/{cheque_no}")

    def history(self, number: str) -> BankAnswer:
        return self._get(f"/accounts/{number}/history")

    def signatures(self, number: str) -> BankAnswer:
        return self._get(f"/accounts/{number}/signatures")

    def signature_image(self, sig_id: int) -> bytes | None:
        try:
            r = self.client.get(f"/signatures/{sig_id}/image")
        except httpx.HTTPError:
            return None
        return r.content if r.status_code == 200 else None

    def record_presentation(self, number: str, cheque_no: str, ref: str) -> bool:
        try:
            r = self.client.post("/presentations", json={"account": number, "cheque_no": cheque_no, "ref": ref})
            return r.status_code in (200, 201)
        except httpx.HTTPError:
            return False

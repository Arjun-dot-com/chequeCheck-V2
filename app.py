"""Entry point kept for compatibility: ``uvicorn app:app --port 8000`` now serves the V2 API.

The V1 /scan and /audit endpoints are still available (legacy adapter) — see api/main.py.
Start the mock bank separately: ``uvicorn mock_bank.app:app --port 8001``.
"""

from api.main import app  # noqa: F401

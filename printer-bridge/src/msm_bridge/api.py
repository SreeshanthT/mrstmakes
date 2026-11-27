"""The Ops core's bridge endpoints (docs/06 "Printer bridge")."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import requests

log = logging.getLogger("msm_bridge.api")

MAX_REPORTS = 50
TIMEOUT = 15


class ApiError(RuntimeError):
    """The API answered, but refused (4xx): retrying the same call will not help."""


@dataclass(frozen=True)
class PrinterInfo:
    id: int
    code: str
    host: str
    serial_no: str
    access_code: str | None
    model: str = ""

    def __repr__(self) -> str:  # never print the access code
        return f"PrinterInfo(id={self.id}, code={self.code!r}, host={self.host!r}, serial_no={self.serial_no!r})"


class OpsApi:
    def __init__(self, base_url: str, token: str, session=None, retries: int = 3, backoff: float = 1.0,
                 sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.session = session or requests.Session()
        self.retries = retries
        self.backoff = backoff
        self._sleep = sleep

    def _call(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        headers = {"Authorization": f"Bridge {self._token}", "Accept": "application/json"}
        for attempt in range(self.retries + 1):
            try:
                res = self.session.request(method, url, headers=headers, timeout=TIMEOUT, **kwargs)
            except requests.RequestException as exc:
                err: Exception = exc
                log.warning("API %s %s failed: %s", method, path, exc.__class__.__name__)
            else:
                if res.status_code < 400:
                    return res.json() if res.content else None
                if res.status_code < 500:
                    body = res.text[:300]
                    raise ApiError(f"{method} {path} refused with {res.status_code}: {body}")
                err = ApiError(f"{method} {path} answered {res.status_code}")
                log.warning("API %s %s answered %s", method, path, res.status_code)
            if attempt < self.retries:
                self._sleep(self.backoff * (2 ** attempt))
        raise ConnectionError(f"API not reachable after {self.retries + 1} tries: {err}")

    def get_printers(self) -> list[PrinterInfo]:
        rows = self._call("GET", "/bridge/printers/") or []
        return [PrinterInfo(id=r["id"], code=r["code"], host=r["host"], serial_no=r["serial_no"],
                            access_code=r.get("access_code"), model=r.get("model", "")) for r in rows]

    def post_status(self, reports: list[dict]) -> int:
        applied = 0
        for start in range(0, len(reports), MAX_REPORTS):
            answer = self._call("POST", "/bridge/status/", json={"reports": reports[start:start + MAX_REPORTS]})
            applied += int((answer or {}).get("applied", 0))
        return applied

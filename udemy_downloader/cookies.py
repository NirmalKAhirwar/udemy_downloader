"""Load the browser-extension cookies.json and turn it into usable auth state.

Cookie values are never logged or printed.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from typing import Any, Optional

from .utils import UdemyDownloaderError

REQUIRED_COOKIES = ("client_id", "access_token")
USEFUL_COOKIES = ("client_id", "access_token", "csrf_token", "csrftoken", "ud_user_jwt", "ufb_acc")


def _expiry(raw: Any) -> Optional[float]:
    if raw in (None, "", 0, False):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    # Cookie-Editor exports milliseconds, EditThisCookie exports seconds.
    if value > 1e11:
        value /= 1000.0
    return value or None


def _format_expiry(expires: Optional[float], discard: bool) -> str:
    if expires is None:
        return "session" if discard else "no expiry"
    stamp = datetime.fromtimestamp(expires)
    flag = "EXPIRED" if expires < time.time() else "valid"
    return f"{stamp:%Y-%m-%d %H:%M} ({flag})"


@dataclass
class CookieRecord:
    name: str
    domain: str
    path: str
    expires: Optional[float]
    discard: bool
    host_only: bool
    secure: bool


class CookieStore:
    def __init__(self, path: Path, records: list[CookieRecord]):
        self.path = path
        self.records = records

    @classmethod
    def load(cls, path: str | Path) -> "CookieStore":
        file_path = Path(path)
        if not file_path.is_file():
            raise UdemyDownloaderError(
                f"Cookie file not found: {file_path}. "
                "Export cookies from a browser logged into your Udemy portal and save it here."
            )
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise UdemyDownloaderError(f"Invalid JSON in {file_path}: {exc}") from None
        if isinstance(data, dict):
            data = data.get("cookies", [])
        if not isinstance(data, list):
            raise UdemyDownloaderError(f"Unsupported cookie format in {file_path}: expected a JSON list")

        records: list[CookieRecord] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            value = item.get("value")
            domain = item.get("domain")
            if not name or value is None or not domain:
                continue
            expires = _expiry(item.get("expirationDate"))
            discard = bool(item.get("session", False)) and expires is None
            records.append(
                CookieRecord(
                    name=str(name),
                    domain=str(domain),
                    path=str(item.get("path") or "/"),
                    expires=expires,
                    discard=discard,
                    host_only=bool(item.get("hostOnly", False)),
                    secure=bool(item.get("secure", False)),
                )
            )
        return cls(file_path, records)

    def new_jar(self) -> CookieJar:
        """Fresh jar per HTTP session; values are read from the file each time."""
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("cookies", [])
        jar = CookieJar()
        for item in raw:
            if not isinstance(item, dict):
                continue
            name, value, domain = item.get("name"), item.get("value"), item.get("domain")
            if not name or value is None or not domain:
                continue
            host_only = bool(item.get("hostOnly", False))
            domain = str(domain).lstrip(".")
            if not host_only:
                domain = "." + domain
            expires = _expiry(item.get("expirationDate"))
            jar.set_cookie(
                Cookie(
                    version=0,
                    name=str(name),
                    value=str(value),
                    port=None,
                    port_specified=False,
                    domain=domain,
                    domain_specified=True,
                    domain_initial_dot=domain.startswith("."),
                    path=str(item.get("path") or "/"),
                    path_specified=True,
                    secure=bool(item.get("secure", False)),
                    expires=expires,
                    discard=(bool(item.get("session", False)) and expires is None),
                    comment=None,
                    comment_url=None,
                    rest={},
                    rfc2109=False,
                )
            )
        return jar

    def udemy_records(self) -> list[CookieRecord]:
        return [r for r in self.records if r.domain.lstrip(".").endswith("udemy.com")]

    def missing_required(self) -> list[str]:
        names = {r.name for r in self.udemy_records()}
        return [name for name in REQUIRED_COOKIES if name not in names]

    def validate(self) -> None:
        missing = self.missing_required()
        if missing:
            found = sorted({r.domain for r in self.records})
            raise UdemyDownloaderError(
                f"{self.path} is missing required Udemy cookies: {', '.join(missing)}. "
                f"Domains currently in the file: {', '.join(found) or '(none)'}. "
                "Log in to your Udemy portal in the browser, re-export cookies to this same "
                "JSON file, then run check-cookies again."
            )

    def auth_headers(self, host: Optional[str] = None) -> dict[str, str]:
        """Build the X-Udemy-* headers from the export, preferring the portal host."""
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("cookies", [])

        def find(name: str) -> Optional[str]:
            matches = [
                item for item in raw
                if isinstance(item, dict)
                and item.get("name") == name
                and str(item.get("domain", "")).lstrip(".").endswith("udemy.com")
            ]
            if host:
                matches.sort(key=lambda item: 0 if str(item.get("domain", "")).lstrip(".") == host else 1)
            return str(matches[0]["value"]) if matches and matches[0].get("value") is not None else None

        headers: dict[str, str] = {}
        client_id = find("client_id")
        token = find("access_token")
        csrf = find("csrf_token") or find("csrftoken")
        if client_id:
            headers["X-Udemy-Client-Id"] = client_id
        if token:
            headers["X-Udemy-Bearer-Token"] = token
            headers["X-Udemy-Authorization"] = f"Bearer {token}"
        if csrf:
            headers["X-CSRFToken"] = csrf
        return headers

    def cookie_header(self, url: str) -> str:
        request = urllib.request.Request(url)
        self.new_jar().add_cookie_header(request)
        return request.get_header("Cookie") or ""

    def describe(self) -> list[str]:
        lines = [f"Cookie file: {self.path}", f"Total cookies: {len(self.records)}"]
        for record in self.records:
            scope = "host-only" if record.host_only else "domain"
            flag = "" if record.name in USEFUL_COOKIES else "  "
            lines.append(
                f"  {flag}{record.name[:26]:<28} {record.domain:<24} {scope:<9} "
                f"{_format_expiry(record.expires, record.discard)}"
            )
        missing = self.missing_required()
        lines.append("Required auth cookies: " + ("OK" if not missing else "MISSING " + ", ".join(missing)))
        return lines

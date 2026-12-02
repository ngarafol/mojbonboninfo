"""Import an authenticated portal session from browser "Copy as cURL".

Bonbon signs users in through Hrvatski Telekom SSO (Google, Apple, ...), so
there is no password the integration could replay and no public OAuth client it
could use to exchange an authorization code: the `bonbon` Keycloak client is
confidential and the token endpoint rejects callers without its secret.

The honest way in is therefore the session the browser already holds. The user
copies one authenticated request from DevTools and the integration replays it.
A user can do that in about fifteen seconds and it keeps working until the
portal session dies - at which point the user already has a reauth prompt.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .cookies import CookieJar

# Headers worth replaying. Everything else Chrome adds (accept-encoding,
# sec-*, priority, ...) either breaks aiohttp or triggers bot heuristics.
REPLAY_HEADERS = frozenset(
    {
        "accept",
        "accept-language",
        "authorization",
        "origin",
        "referer",
        "user-agent",
    }
)

ALLOWED_HOSTS = ("bonbon.hr", "hrvatskitelekom.hr")
API_URL_FOR_IMPORT = "https://api4.bonbon.hr"


URL_RE = re.compile(r"https?://[^\s'\"^]+")
COOKIE_RE = re.compile(r"cookie\s*[\"']?\s*:\s*[\"']?([^\"'\\\n]+)", re.IGNORECASE)
METHOD_RE = re.compile(r"(?:-X|--request)\s+[\"']?(OPTIONS|GET|POST|HEAD)", re.IGNORECASE)


class SessionImportError(ValueError):
    """Raised when the pasted text is not a usable portal session."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(slots=True)
class PortalSession:
    """Everything needed to talk to the portal on the user's behalf."""

    url: str
    cookies: CookieJar = field(default_factory=CookieJar)
    headers: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialise for the config entry / storage."""
        return {
            "url": self.url,
            "cookies": self.cookies.as_list(),
            "headers": self.headers,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortalSession:
        """Deserialise from the config entry / storage."""
        return cls(
            url=data.get("url", ""),
            cookies=CookieJar.from_list(data.get("cookies")),
            headers=dict(data.get("headers") or {}),
        )


def parse_curl(text: str) -> PortalSession:
    """Build a PortalSession from "Copy as cURL", "Copy as fetch" or a Cookie header.

    Browsers are not consistent about this: bash and cmd exports quote and wrap
    differently, the copy may be a fetch() call, and the easy mistake is to grab
    the OPTIONS preflight row - which carries no session. Each case gets its own
    reason so the dialog can say what is actually wrong.
    """
    cleaned = _normalise(text)
    if not cleaned:
        raise SessionImportError("empty")

    method = METHOD_RE.search(cleaned)
    if method and method.group(1).upper() == "OPTIONS":
        raise SessionImportError("options_request")

    url: str | None = None
    headers: dict[str, str] = {}
    cookies: list[str] = []

    try:
        parts = shlex.split(cleaned)
    except ValueError:
        parts = []

    index = 0
    while index < len(parts):
        part = parts[index]
        if part in ("-H", "--header") and index + 1 < len(parts):
            name, _, value = parts[index + 1].partition(":")
            headers[name.strip().lower()] = value.strip()
            index += 2
            continue
        if part in ("-b", "--cookie") and index + 1 < len(parts):
            cookies.append(parts[index + 1])
            index += 2
            continue
        if part in ("-A", "--user-agent") and index + 1 < len(parts):
            headers["user-agent"] = parts[index + 1]
            index += 2
            continue
        if part in ("--data", "--data-raw", "--data-binary", "-d") and index + 1 < len(
            parts
        ):
            index += 2
            continue
        if part.startswith("-"):
            index += 1
            continue
        if part.startswith("http") and url is None:
            url = part
        index += 1

    cookie_header = headers.pop("cookie", None)
    if cookie_header:
        cookies.append(cookie_header)

    # Anything shlex could not make sense of (cmd quoting, fetch() syntax) is
    # still salvageable with plain patterns.
    if url is None:
        match = URL_RE.search(cleaned)
        url = match.group(0).rstrip("^\"',") if match else None
    if not cookies:
        match = COOKIE_RE.search(cleaned)
        if match:
            cookies.append(match.group(1).strip())

    if url is None:
        if "=" in cleaned and "http" not in cleaned.lower():
            return _parse_cookie_header(cleaned)
        raise SessionImportError("no_url")

    return _build(url, cookies, headers)


def _normalise(text: str) -> str:
    """Undo the line wrapping and escaping of every "copy as" dialect."""
    cleaned = text.strip().replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"\^[ \t]*\n", " ", cleaned)
    cleaned = cleaned.replace('^"', '"').replace("^'", "'")
    cleaned = re.sub(r"\\[ \t]*\n", " ", cleaned)
    return cleaned.strip()


def _cookie_domain(host: str) -> str:
    """Return the domain a host's cookies should be scoped to."""
    for allowed in ALLOWED_HOSTS:
        if host == allowed or host.endswith(f".{allowed}"):
            return allowed
    raise SessionImportError("wrong_host")


def merge_sessions(primary: PortalSession, extra: PortalSession) -> PortalSession:
    """Fold a second export (usually the SSO one) into the portal session."""
    for key, cookie in extra.cookies.cookies.items():
        primary.cookies.cookies[key] = cookie
    for name, value in extra.headers.items():
        primary.headers.setdefault(name, value)
    return primary


def _parse_cookie_header(text: str) -> PortalSession:
    """Fallback: the user pasted only a Cookie header."""
    value = text[len("cookie:") :].strip() if text.lower().startswith("cookie:") else text
    if "=" not in value:
        raise SessionImportError("no_cookie")
    return _build(API_URL_FOR_IMPORT, [value], {})


def _build(url: str, cookies: list[str], headers: dict[str, str]) -> PortalSession:
    """Validate the request and turn it into a PortalSession."""
    host = (urlsplit(url).hostname or "").lower()
    if not any(host == allowed or host.endswith(f".{allowed}") for allowed in ALLOWED_HOSTS):
        raise SessionImportError("wrong_host")

    # The export never carries cookie attributes, so scope them to the whole
    # domain they came from: the portal session is issued for .bonbon.hr (api4
    # and www), the SSO session for .hrvatskitelekom.hr.
    domain = _cookie_domain(host)
    jar = CookieJar()
    for raw in cookies:
        jar.update_from_headers(f"https://{domain}/", [raw])
    for cookie in jar.cookies.values():
        cookie.domain = domain
        cookie.domain_cookie = True
    if not jar:
        raise SessionImportError("no_cookie")

    replayed = {
        name: value
        for name, value in headers.items()
        if name in REPLAY_HEADERS and value
    }
    replayed.setdefault("accept", "application/json, text/plain, */*")
    return PortalSession(url=url, cookies=jar, headers=replayed)

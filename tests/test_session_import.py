"""Cookie jar and session import tests."""

from __future__ import annotations

import time

from bonbon_under_test.cookies import CookieJar
from bonbon_under_test.session_import import (
    merge_sessions,
    SessionImportError,
    parse_curl,
)

URL = "https://www.bonbon.hr/moj-bonbon"


def jar_with(*headers: str, url: str = URL) -> CookieJar:
    jar = CookieJar()
    jar.update_from_headers(url, headers)
    return jar


def test_set_cookie_is_scoped_to_host() -> None:
    jar = jar_with("portalsession=abc; Path=/; HttpOnly")
    assert jar.header_for(URL) == "portalsession=abc"
    assert jar.header_for("https://www.bonbon.hr/api/x") == "portalsession=abc"
    assert jar.header_for("https://evil.example/") is None


def test_domain_cookie_reaches_subdomains_only() -> None:
    jar = jar_with("sso=1; Domain=.bonbon.hr; Path=/")
    assert jar.header_for("https://api.bonbon.hr/") == "sso=1"
    assert jar.header_for("https://notbonbon.hr/") is None


def test_path_and_secure() -> None:
    jar = jar_with("a=1; Path=/api")
    assert jar.header_for("https://www.bonbon.hr/api/moj") == "a=1"
    assert jar.header_for("https://www.bonbon.hr/moj-bonbon") is None

    secure = jar_with("b=2; Secure")
    assert secure.header_for("https://www.bonbon.hr/") == "b=2"
    assert secure.header_for("http://www.bonbon.hr/") is None


def test_expiry_is_dropped() -> None:
    jar = jar_with("gone=1; Max-Age=0")
    assert not jar
    assert jar.header_for(URL) is None

    jar = jar_with("soon=1; Max-Age=60")
    assert jar.header_for(URL) == "soon=1"


def test_roundtrip_through_storage() -> None:
    jar = jar_with("a=1", "b=2; Max-Age=3600")
    restored = CookieJar.from_list(jar.as_list())
    header = restored.header_for(URL) or ""
    assert "a=1" in header and "b=2" in header


def test_expired_cookie_is_not_restored() -> None:
    data = [
        {
            "name": "old",
            "value": "1",
            "domain": "www.bonbon.hr",
            "path": "/",
            "expires": time.time() - 10,
        }
    ]
    assert not CookieJar.from_list(data)


def test_parse_bash_curl() -> None:
    curl = """curl 'https://www.bonbon.hr/api/moj-bonbon/account?x=1' \\
      -H 'accept: application/json' \\
      -H 'cookie: portalsession=abc; sso=xyz' \\
      -H 'user-agent: Mozilla/5.0' \\
      -H 'sec-ch-ua: "Chromium";v="131"' \\
      --compressed"""
    portal = parse_curl(curl)
    assert portal.url.startswith("https://www.bonbon.hr/api/")
    assert portal.headers["user-agent"] == "Mozilla/5.0"
    assert "sec-ch-ua" not in portal.headers
    header = portal.cookies.header_for(URL) or ""
    assert "portalsession=abc" in header
    assert "sso=xyz" in header


def test_parse_curl_keeps_authorization_header() -> None:
    curl = (
        "curl 'https://www.bonbon.hr/api/x' "
        "-H 'authorization: Bearer eyJhbGci' "
        "-H 'cookie: a=1'"
    )
    portal = parse_curl(curl)
    assert portal.headers["authorization"] == "Bearer eyJhbGci"


def test_parse_windows_cmd_copy_with_crlf() -> None:
    """Chrome's "Copy as cURL (cmd)" wraps with ^ and quotes with ^"."""
    curl = (
        'curl ^"https://api4.bonbon.hr/msisdn_data/list-all^" ^\r\n'
        '  -H ^"accept: application/json^" ^\r\n'
        '  -H ^"cookie: PHPSESSID=abc123; bonbon_user=42^" ^\r\n'
        "  --compressed"
    )
    portal = parse_curl(curl)
    header = portal.cookies.header_for("https://api4.bonbon.hr/x") or ""
    assert "PHPSESSID=abc123" in header
    assert "bonbon_user=42" in header


def test_parse_fetch_copy() -> None:
    """Chrome's "Copy as fetch" ends up in the same session."""
    fetch = (
        'fetch("https://api4.bonbon.hr/msisdn_data/list-all", {\n'
        '  "headers": {"cookie": "PHPSESSID=abc123"},\n'
        '  "body": "{}",\n  "method": "POST"\n});'
    )
    portal = parse_curl(fetch)
    assert "PHPSESSID=abc123" in (portal.cookies.header_for("https://www.bonbon.hr/") or "")


def test_options_preflight_is_named() -> None:
    """The OPTIONS row is the classic wrong pick; say so instead of "invalid"."""
    curl = (
        "curl 'https://api4.bonbon.hr/msisdn_data/list-all' -X OPTIONS "
        "-H 'accept: */*'"
    )
    try:
        parse_curl(curl)
    except SessionImportError as err:
        assert err.reason == "options_request"
    else:
        raise AssertionError("expected options_request")


def test_request_without_cookies_is_named() -> None:
    curl = "curl 'https://api4.bonbon.hr/msisdn_data/list-all' -H 'accept: json'"
    try:
        parse_curl(curl)
    except SessionImportError as err:
        assert err.reason == "no_cookie"
    else:
        raise AssertionError("expected no_cookie")


def test_copied_cookie_reaches_the_api_host() -> None:
    """A session copied on www must also be sent to api4."""
    portal = parse_curl(
        "curl 'https://www.bonbon.hr/profil' -H 'cookie: PHPSESSID=abc123'"
    )
    assert "PHPSESSID=abc123" in (
        portal.cookies.header_for("https://api4.bonbon.hr/msisdn_data/list-all") or ""
    )


def test_sso_cookies_are_scoped_to_the_sso_host() -> None:
    """The Keycloak export must never be sent to bonbon.hr and vice versa."""
    sso = parse_curl(
        "curl 'https://login.hrvatskitelekom.hr/realms/Bonbon/protocol/openid-connect/auth' "
        "-H 'cookie: KEYCLOAK_IDENTITY=abc; KEYCLOAK_SESSION=xyz'"
    )
    portal = parse_curl(
        "curl 'https://api4.bonbon.hr/msisdn_data/list-all' -H 'cookie: PHPSESSID=1'"
    )
    merged = merge_sessions(portal, sso)

    api = merged.cookies.header_for("https://api4.bonbon.hr/x") or ""
    sso_header = (
        merged.cookies.header_for(
            "https://login.hrvatskitelekom.hr/realms/Bonbon/protocol/openid-connect/auth"
        )
        or ""
    )
    assert "PHPSESSID=1" in api
    assert "KEYCLOAK" not in api
    assert "KEYCLOAK_IDENTITY=abc" in sso_header
    assert "PHPSESSID" not in sso_header


def test_parse_cookie_header_only() -> None:
    portal = parse_curl("Cookie: portalsession=abc; other=1")
    assert "portalsession=abc" in (portal.cookies.header_for(URL) or "")


def test_rejects_unusable_input() -> None:
    for text in (
        "",
        "curl 'https://example.com/' -H 'cookie: a=1'",
        "curl 'https://www.bonbon.hr/api' -H 'accept: json'",
        "hello world",
    ):
        try:
            parse_curl(text)
        except SessionImportError:
            continue
        raise AssertionError(f"expected SessionImportError for {text!r}")

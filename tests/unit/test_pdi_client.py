"""PdiClient against a mock HTTP transport: host lock, auth latch, request shape."""

from collections.abc import Iterator

import httpx
import pytest

from understudy.pdi import client as pdi_mod
from understudy.pdi.client import PdiAuthStop, PdiClient, PdiError
from understudy.settings import SettingsError

HOST = "dev000001.service-now.com"
ENV = {
    "SN_INSTANCE_URL": f"https://{HOST}",
    "SN_ALLOWED_HOST": HOST,
    "SN_USERNAME": "eval.user",
    "SN_PASSWORD": "pw-not-real",
}


@pytest.fixture(autouse=True)
def _reset_latch() -> Iterator[None]:
    pdi_mod.reset_auth_latch_for_tests()
    yield
    pdi_mod.reset_auth_latch_for_tests()


def client(handler: httpx.MockTransport) -> PdiClient:
    return PdiClient(ENV, transport=handler)


def test_host_lock_applies_before_any_request() -> None:
    with pytest.raises(SettingsError):
        PdiClient({**ENV, "SN_INSTANCE_URL": "https://acme.service-now.com"})


def test_query_builds_the_table_api_request() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"result": [{"sys_id": "x"}]})

    rows = client(httpx.MockTransport(handler)).query("incident", "active=true", fields=["number"])
    assert rows == [{"sys_id": "x"}]
    req = seen[0]
    assert req.url.host == HOST and req.url.path == "/api/now/table/incident"
    assert req.url.params["sysparm_query"] == "active=true"
    assert req.url.params["sysparm_fields"] == "number"
    assert req.headers["authorization"].startswith("Basic ")


def test_one_401_stops_every_later_request() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"error": {"message": "User Not Authenticated"}})

    c = client(httpx.MockTransport(handler))
    with pytest.raises(PdiAuthStop):
        c.count("incident")
    with pytest.raises(PdiAuthStop):
        c.count("incident")
    assert calls == 1  # the second call never left the process


def test_redirects_and_errors() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/incident"):
            return httpx.Response(302, headers={"Location": "https://evil.example/"})
        return httpx.Response(400, json={"error": {"message": "Invalid table"}})

    c = client(httpx.MockTransport(handler))
    with pytest.raises(PdiError, match="redirect"):
        c.query("incident")
    with pytest.raises(PdiError, match="Invalid table"):
        c.query("other")


def test_identifiers_are_validated_before_sending() -> None:
    c = client(httpx.MockTransport(lambda r: httpx.Response(200, json={"result": {}})))
    with pytest.raises(ValueError, match="table"):
        c.query("incident;drop")
    with pytest.raises(ValueError, match="sys_id"):
        c.get("incident", "../../etc")


def test_client_keeps_no_session_cookie() -> None:
    """Each request is its own PDI session (a kept session blocked cleanup, M14)."""
    seen: list[str | None] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers.get("Cookie"))
        return httpx.Response(
            200,
            json={"result": []},
            headers={"Set-Cookie": "JSESSIONID=abc; Path=/; Secure"},
        )

    c = client(httpx.MockTransport(handler))
    c.query("incident", "active=true")
    c.query("incident", "active=true")
    assert seen == [None, None]


def test_error_message_includes_the_detail() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403, json={"error": {"message": "Operation Failed", "detail": "Aborted by rule X"}}
        )

    with pytest.raises(PdiError, match="Operation Failed: Aborted by rule X"):
        client(httpx.MockTransport(handler)).delete("incident", "a" * 32)

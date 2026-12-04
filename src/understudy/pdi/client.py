"""Host-locked Table API client for graders and fixtures (SPEC §5.2, §11).

Never the agent's tool layer: graders read the PDI directly, so a switchboard bug can't
hide a failed run. Every request goes to the one origin built from SN_INSTANCE_URL after
the host lock; redirects are refused; one 401 stops all further requests (account
lockout rule) until the process restarts and the owner has looked.
"""

from __future__ import annotations

import http.cookiejar
import re
from typing import Any, cast

import httpx

from understudy.settings import check_pdi_url, require

_TABLE = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_SYS_ID = re.compile(r"^[0-9a-f]{32}$")
_auth_stopped = False  # process-wide latch: one 401 and we never send again


class PdiAuthStop(RuntimeError):
    """The PDI rejected the credentials once. Stop and ask the owner; never retry."""


class PdiError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"PDI HTTP {status}: {message}")
        self.status = status


def _table(name: str) -> str:
    if not _TABLE.match(name):
        raise ValueError(f"invalid table name {name!r}")
    return name


def _sys_id(value: str) -> str:
    if not _SYS_ID.match(value):
        raise ValueError("invalid sys_id")
    return value


class PdiClient:
    def __init__(
        self,
        env: dict[str, str],
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        require(env, "SN_INSTANCE_URL", "SN_ALLOWED_HOST", "SN_USERNAME", "SN_PASSWORD")
        self.host = check_pdi_url(env["SN_INSTANCE_URL"], env["SN_ALLOWED_HOST"])
        self.user = env["SN_USERNAME"]
        # No session cookies: every request is its own ServiceNow session. A kept session
        # took the run's update set as its current one (set by the model through
        # switchboard), and the PDI then refused to delete that set in cleanup (M14).
        no_cookies = http.cookiejar.CookieJar(
            http.cookiejar.DefaultCookiePolicy(allowed_domains=[])
        )
        self._http = httpx.Client(
            base_url=f"https://{self.host}",
            cookies=no_cookies,
            auth=(env["SN_USERNAME"], env["SN_PASSWORD"]),
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=timeout_s,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PdiClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ transport

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        global _auth_stopped
        if _auth_stopped:
            raise PdiAuthStop("an earlier request got 401; not sending more (ask the owner)")
        if not path.startswith("/api/now/"):
            raise ValueError("only /api/now/ paths are allowed")
        resp = self._http.request(method, path, params=params, json=body)
        if resp.url.host != self.host:  # defence in depth: base_url pins it already
            raise PdiError(0, "response came from an unexpected host")
        if resp.status_code == 401:
            _auth_stopped = True
            raise PdiAuthStop("PDI returned 401: stopping all requests (one-401 rule)")
        if resp.is_redirect:
            raise PdiError(resp.status_code, "redirect refused")
        if resp.status_code == 204:
            return None
        if resp.status_code >= 400:
            raise PdiError(resp.status_code, _error_message(resp))
        return resp.json()

    # ------------------------------------------------------------ Table API

    def query(
        self,
        table: str,
        query: str = "",
        *,
        fields: list[str] | None = None,
        limit: int = 100,
        display: bool = False,
    ) -> list[dict[str, Any]]:
        params = {
            "sysparm_query": query,
            "sysparm_limit": str(max(1, min(limit, 1000))),
            "sysparm_display_value": "true" if display else "false",
            "sysparm_exclude_reference_link": "true",
        }
        if fields:
            params["sysparm_fields"] = ",".join(fields)
        data = self._request("GET", f"/api/now/table/{_table(table)}", params=params)
        return cast(list[dict[str, Any]], data["result"])

    def get(self, table: str, sys_id: str, *, display: bool = False) -> dict[str, Any]:
        params = {
            "sysparm_display_value": "true" if display else "false",
            "sysparm_exclude_reference_link": "true",
        }
        data = self._request(
            "GET", f"/api/now/table/{_table(table)}/{_sys_id(sys_id)}", params=params
        )
        return cast(dict[str, Any], data["result"])

    def count(self, table: str, query: str = "") -> int:
        params = {"sysparm_count": "true", "sysparm_query": query}
        data = self._request("GET", f"/api/now/stats/{_table(table)}", params=params)
        return int(data["result"]["stats"]["count"])

    def create(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        data = self._request("POST", f"/api/now/table/{_table(table)}", body=values)
        return cast(dict[str, Any], data["result"])

    def update(self, table: str, sys_id: str, values: dict[str, Any]) -> dict[str, Any]:
        path = f"/api/now/table/{_table(table)}/{_sys_id(sys_id)}"
        data = self._request("PATCH", path, body=values)
        return cast(dict[str, Any], data["result"])

    def delete(self, table: str, sys_id: str) -> None:
        self._request("DELETE", f"/api/now/table/{_table(table)}/{_sys_id(sys_id)}")


def _error_message(resp: httpx.Response) -> str:
    """ServiceNow's error message, without echoing request values."""
    try:
        err = resp.json().get("error", {})
        message = str(err.get("message") or resp.reason_phrase)
        detail = str(err.get("detail") or "")
        # The detail names the reason (a business rule, an ACL); "Operation Failed" alone
        # hid why an update set delete was refused (M14).
        return (f"{message}: {detail}" if detail else message)[:600]
    except ValueError:
        return resp.reason_phrase


def reset_auth_latch_for_tests() -> None:
    global _auth_stopped
    _auth_stopped = False

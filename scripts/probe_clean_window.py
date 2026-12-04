"""M4 PDI check (read-only): does `sys_created_on>=<raw UTC value>` compare in UTC?

Cleanup (SPEC §5.4) finds a run's records with `sys_created_by=<user>^sys_created_on>=<UTC>`.
This probe reads the integration user's own sys_user record and counts it back with its
raw created time (expect 1) and that time plus one second (expect 0). If the user's time
zone is GMT/UTC the answer is the same either way; that is reported as such. Then it runs
the F1 residue scan over the last 24 hours. Prints yes/no answers only, never values.

Usage: uv run python scripts/probe_clean_window.py
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from understudy.pdi.cleanup import FAMILY_TABLES, STAMP, scan
from understudy.pdi.client import PdiClient
from understudy.settings import load_env

REPO = Path(__file__).resolve().parents[1]


def main() -> None:
    env = load_env(REPO / ".env")
    with PdiClient(env) as pdi:
        (me,) = pdi.query(
            "sys_user", f"user_name={pdi.user}", fields=["sys_id", "sys_created_on", "time_zone"]
        )
        created = me["sys_created_on"]
        plus1 = (datetime.strptime(created, STAMP) + timedelta(seconds=1)).strftime(STAMP)
        at = pdi.count("sys_user", f"sys_id={me['sys_id']}^sys_created_on>={created}")
        after = pdi.count("sys_user", f"sys_id={me['sys_id']}^sys_created_on>={plus1}")
        tz = me.get("time_zone") or ""
        if not tz:
            props = pdi.query("sys_properties", "name=glide.sys.default.tz", fields=["value"])
            tz = (props[0]["value"] if props else "") or "(system default, unset)"
        utc_like = tz.upper() in {"GMT", "UTC", "ETC/UTC", "ETC/GMT"}
        print(f"count at created time (want 1): {at}")
        print(f"count one second later (want 0): {after}")
        print(f"integration user's time zone is GMT/UTC: {utc_like}")
        if at == 1 and after == 0:
            verdict = "yes" if not utc_like else "yes for this user (GMT): cleanup is safe as is"
        else:
            verdict = "NO: do not run cleanup until window_query is fixed"
        print(f"verdict: literal date-times compare as UTC: {verdict}")
        since = (datetime.now(UTC) - timedelta(hours=24)).strftime(STAMP)
        found = scan(pdi, FAMILY_TABLES["F1-incident"], since)
        print(f"F1 residue scan, last 24 h (read-only): {len(found)} record(s) by the eval user")


if __name__ == "__main__":
    main()

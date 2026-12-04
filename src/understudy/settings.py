"""Environment loading and the PDI host lock (SPEC §11, §13).

Values from `.env` are never printed or logged; callers refer to variables by name.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

PDI_HOST_PATTERN = re.compile(r"^dev\d+\.service-now\.com$")


class SettingsError(RuntimeError):
    """A missing or invalid setting. Messages name the variable, never its value."""


def parse_env(text: str) -> dict[str, str]:
    """Parse dotenv-style text: `KEY=VALUE`, optional `export `, `#` comments.

    A quoted value keeps everything inside the quotes, including `#`. In an unquoted
    value, ` #` starts a comment. (switchboard's M3 found an unquoted `#` silently
    truncating a password, so quoting is the documented way.)
    """
    out: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            # Only the line number: the line itself might be a secret.
            raise SettingsError(f"malformed line {lineno} in env file")
        value = value.strip()
        if value[:1] in {'"', "'"}:
            quote = value[0]
            end = value.find(quote, 1)
            if end == -1:
                raise SettingsError(f"unterminated quote for {key}")
            value = value[1:end]
        else:
            value = value.split(" #", 1)[0].rstrip()
        out[key] = value
    return out


def load_env(path: Path) -> dict[str, str]:
    """Read an env file. A missing file is an error naming the path."""
    if not path.is_file():
        raise SettingsError(f"env file not found: {path}")
    return parse_env(path.read_text(encoding="utf-8"))


def require(env: dict[str, str], *names: str) -> None:
    """Fail if any variable is missing or empty (names only in the message)."""
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise SettingsError(f"missing settings: {', '.join(missing)}")


def check_pdi_url(url: str, allowed_host: str) -> str:
    """Return the host of `url` if it is the allowed personal developer instance.

    The host must equal `allowed_host` and match `devNNN.service-now.com`, and the
    URL must be https with no credentials, port or path beyond `/`.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        raise SettingsError("SN_INSTANCE_URL must use https")
    if parts.username or parts.password or parts.port:
        raise SettingsError("SN_INSTANCE_URL must not contain credentials or a port")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise SettingsError("SN_INSTANCE_URL must be the instance origin only")
    if not PDI_HOST_PATTERN.match(host):
        raise SettingsError("SN_INSTANCE_URL is not a personal developer instance host")
    if host != allowed_host.strip().lower():
        raise SettingsError("SN_INSTANCE_URL host does not equal SN_ALLOWED_HOST")
    return host

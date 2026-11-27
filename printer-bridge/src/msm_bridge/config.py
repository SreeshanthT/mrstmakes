"""Settings from the environment, or from a bridge.toml file next to where the bridge runs.

    MSM_API_URL       the Ops core, e.g. https://ops.example.com/api/v1 (http:// only for localhost)
    MSM_BRIDGE_TOKEN  from `manage.py create_bridge <name>` on the Ops core
    MSM_PUSH_SECONDS  heartbeat: report every printer at least this often (default 10)
    MSM_REFRESH_SECONDS  how often the printer list is read again (default 300)
    MSM_LOG_FILE      optional rotating log file
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    api_url: str
    token: str
    push_seconds: float = 10.0
    refresh_seconds: float = 300.0
    log_file: str = ""

    def __repr__(self) -> str:  # never print the token
        return f"Config(api_url={self.api_url!r}, token='***', push_seconds={self.push_seconds}, " \
               f"refresh_seconds={self.refresh_seconds}, log_file={self.log_file!r})"


def load(path: str | os.PathLike | None = None, env: dict | None = None) -> Config:
    env = dict(os.environ if env is None else env)
    values: dict = {}
    file = Path(path) if path else Path("bridge.toml")
    if file.exists():
        with file.open("rb") as fh:
            values = {k.lower(): v for k, v in tomllib.load(fh).items()}
    elif path:
        raise ConfigError(f"Config file not found: {file}")

    def pick(name: str, default=None):
        return env.get(f"MSM_{name.upper()}", values.get(name, default))

    api_url = str(pick("api_url", "")).rstrip("/")
    token = str(pick("bridge_token", "") or values.get("token", ""))
    if not api_url or not token:
        raise ConfigError("Set MSM_API_URL and MSM_BRIDGE_TOKEN (or api_url and bridge_token in bridge.toml).")
    url = urlparse(api_url)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ConfigError(f"MSM_API_URL is not a web address: {api_url}")
    if url.scheme == "http" and url.hostname not in LOCAL_HOSTS:
        raise ConfigError("MSM_API_URL must use https:// (the token and printer codes travel over it).")
    try:
        push = float(pick("push_seconds", 10))
        refresh = float(pick("refresh_seconds", 300))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Bad number in the settings: {exc}") from None
    if push < 1 or refresh < 10:
        raise ConfigError("MSM_PUSH_SECONDS must be at least 1 and MSM_REFRESH_SECONDS at least 10.")
    return Config(api_url=api_url, token=token, push_seconds=push, refresh_seconds=refresh,
                  log_file=str(pick("log_file", "") or ""))

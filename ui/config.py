"""Runtime configuration for the NiceGUI server.

Production secrets must come from the environment.  Development gets a fresh
cryptographically-random secret so the application never falls back to a
well-known key; the trade-off is that local browser sessions are reset after a
restart unless ``SNOWTIME_STORAGE_SECRET`` is set explicitly.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})
_PRODUCTION_NAMES = frozenset({"prod", "production"})
_DEVELOPMENT_NAMES = frozenset({"dev", "development", "test"})
_MIN_SECRET_LENGTH = 32


@dataclass(frozen=True)
class ServerSettings:
    host: str
    port: int
    storage_secret: str = field(repr=False)
    secure_cookies: bool
    reconnect_timeout: float


def _parse_bool(value: str, *, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise RuntimeError(f"{name} 必须是 true/false、1/0、yes/no 或 on/off")


def load_server_settings(environ: Mapping[str, str] | None = None) -> ServerSettings:
    """Validate environment-backed server settings.

    ``SNOWTIME_ENV=production`` intentionally fails closed when the storage
    secret is absent or cookies are configured without the HTTPS-only flag.
    """

    env = os.environ if environ is None else environ
    environment = env.get("SNOWTIME_ENV", "development").strip().lower()
    if environment not in _PRODUCTION_NAMES | _DEVELOPMENT_NAMES:
        raise RuntimeError("SNOWTIME_ENV 必须是 development、test 或 production")
    is_production = environment in _PRODUCTION_NAMES

    host = env.get("HOST", "0.0.0.0").strip()
    if not host:
        raise RuntimeError("HOST 不能为空")

    try:
        port = int(env.get("PORT", "8080"))
    except ValueError as exc:
        raise RuntimeError("PORT 必须是整数") from exc
    if not 1 <= port <= 65535:
        raise RuntimeError("PORT 必须位于 1..65535")

    storage_secret = env.get("SNOWTIME_STORAGE_SECRET", "")
    if storage_secret != storage_secret.strip():
        raise RuntimeError("SNOWTIME_STORAGE_SECRET 首尾不能包含空白字符")
    if not storage_secret:
        if is_production:
            raise RuntimeError("生产环境必须设置 SNOWTIME_STORAGE_SECRET")
        storage_secret = secrets.token_urlsafe(32)
    if len(storage_secret) < _MIN_SECRET_LENGTH:
        raise RuntimeError(f"SNOWTIME_STORAGE_SECRET 至少需要 {_MIN_SECRET_LENGTH} 个字符")

    secure_default = "true" if is_production else "false"
    secure_cookies = _parse_bool(
        env.get("SNOWTIME_SECURE_COOKIES", secure_default),
        name="SNOWTIME_SECURE_COOKIES",
    )
    if is_production and not secure_cookies:
        raise RuntimeError("生产环境必须启用 SNOWTIME_SECURE_COOKIES")

    try:
        reconnect_timeout = float(env.get("SNOWTIME_RECONNECT_TIMEOUT", "15"))
    except ValueError as exc:
        raise RuntimeError("SNOWTIME_RECONNECT_TIMEOUT 必须是数字") from exc
    if not 1 <= reconnect_timeout <= 300:
        raise RuntimeError("SNOWTIME_RECONNECT_TIMEOUT 必须位于 1..300 秒")

    return ServerSettings(
        host=host,
        port=port,
        storage_secret=storage_secret,
        secure_cookies=secure_cookies,
        reconnect_timeout=reconnect_timeout,
    )


__all__ = ["ServerSettings", "load_server_settings"]

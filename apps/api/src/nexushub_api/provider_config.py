"""Validation, masking and merging of an agent's ``provider_config``.

``provider_config`` is free-form JSON so new provider options do not need a
schema migration, but the keys the runner actually consumes are validated
on write. A bad ``timeout`` or ``base_url`` is a 422 at configuration time
instead of a crashed run later.

Secrets (``api_key`` and friends) are masked in every response. Clients
that read an agent and send its ``provider_config`` back unchanged would
otherwise overwrite the stored secret with its own mask; ``restore_masked``
keeps the stored value whenever an incoming value is exactly that mask.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

#: Upper bound on the serialized size of one agent's provider_config.
MAX_PROVIDER_CONFIG_BYTES = 16_384
#: Upper bound on a provider request timeout, in seconds.
MAX_TIMEOUT_SECONDS = 600.0

# Keys whose values must never leave the server verbatim. Matching is
# case-insensitive and applied recursively, so nested secrets are covered.
SECRET_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "client_secret",
        "password",
        "private_key",
        "secret",
        "secret_key",
        "token",
    }
)

_MASK_PREFIX = "***"


def is_secret_key(key: str) -> bool:
    return key.lower() in SECRET_KEYS


def mask_secret(value: str) -> str:
    """Mask a secret, keeping a 4-character tail for identification."""
    return f"{_MASK_PREFIX}{value[-4:]}" if len(value) > 4 else _MASK_PREFIX


def _mask_value(key: str, value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _mask_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(key, item) for item in value]
    if is_secret_key(key) and isinstance(value, str) and value:
        return mask_secret(value)
    return value


def mask_provider_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Redact secret-looking values anywhere in ``cfg``."""
    return {key: _mask_value(key, value) for key, value in (cfg or {}).items()}


def _restore(key: str, incoming: Any, stored: Any) -> Any:
    if isinstance(incoming, dict):
        stored_map = stored if isinstance(stored, dict) else {}
        return {k: _restore(str(k), v, stored_map.get(k)) for k, v in incoming.items()}
    if (
        is_secret_key(key)
        and isinstance(incoming, str)
        and isinstance(stored, str)
        and stored
        and incoming == mask_secret(stored)
    ):
        return stored
    return incoming


def restore_masked(incoming: dict[str, Any], stored: dict[str, Any] | None) -> dict[str, Any]:
    """Replace echoed masks in ``incoming`` with the secrets they stand for."""
    stored = stored or {}
    return {key: _restore(key, value, stored.get(key)) for key, value in incoming.items()}


def _validate_base_url(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("provider_config.base_url must be a non-empty string")
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("provider_config.base_url must be an absolute http(s) URL")
    if parts.username or parts.password:
        raise ValueError(
            "provider_config.base_url must not embed credentials; use api_key instead"
        )
    return value.strip()


def validate_provider_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Check the keys the runner consumes; leave unknown keys untouched."""
    size = len(json.dumps(cfg, default=str))
    if size > MAX_PROVIDER_CONFIG_BYTES:
        raise ValueError(
            f"provider_config is {size} bytes; the limit is {MAX_PROVIDER_CONFIG_BYTES}"
        )
    if "base_url" in cfg and cfg["base_url"] is not None:
        cfg = {**cfg, "base_url": _validate_base_url(cfg["base_url"])}
    if cfg.get("api_key") is not None and not isinstance(cfg["api_key"], str):
        raise ValueError("provider_config.api_key must be a string")
    if cfg.get("timeout") is not None:
        timeout = cfg["timeout"]
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("provider_config.timeout must be a number of seconds")
        if not 0 < timeout <= MAX_TIMEOUT_SECONDS:
            raise ValueError(
                f"provider_config.timeout must be in (0, {MAX_TIMEOUT_SECONDS:g}] seconds"
            )
    if cfg.get("max_retries") is not None:
        retries = cfg["max_retries"]
        if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 10:
            raise ValueError("provider_config.max_retries must be an integer between 0 and 10")
    headers = cfg.get("default_headers")
    headers_valid = headers is None or (
        isinstance(headers, dict)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())
    )
    if not headers_valid:
        raise ValueError("provider_config.default_headers must map strings to strings")
    return cfg

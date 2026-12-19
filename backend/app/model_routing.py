"""Select a model before sending user data. Never replay a submitted request here."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps

import httpx

from . import config


@dataclass(frozen=True)
class Route:
    mode: str
    upstream: config.IntranetProvider | None
    reason: str
    dual: bool = False
    blocked: bool = False

    @property
    def provider(self):
        return "intranet" if self.upstream else "deepseek"


_current: ContextVar[Route | None] = ContextVar("model_route", default=None)
_lock = threading.Lock()
_health: dict[config.IntranetProvider, tuple[float, bool]] = {}
_PROBE_SECONDS = 20


def _probe(upstream, key):
    """Only a model catalogue request, never inference, redirects, or system proxy."""
    try:
        with httpx.Client(timeout=0.9, follow_redirects=False, trust_env=False) as client:
            response = client.get(upstream.base_url + "/models", headers={"Authorization": f"Bearer {key}"})
            if response.status_code in (404, 405, 501):
                return client.get(upstream.base_url.removesuffix("/v1") + "/health").is_success
            if not response.is_success:
                return False
            body = response.json()
            return isinstance(body, dict) and any(
                isinstance(row, dict) and row.get("id") == upstream.model for row in body.get("data") or []
            )
    except (httpx.HTTPError, ValueError, TypeError, UnicodeError):
        return False


def _available(upstream, key):
    with _lock:
        until, ready = _health.get(upstream, (0, False))
        if time.monotonic() < until:
            return ready
        ready = _probe(upstream, key)
        _health.clear()
        _health[upstream] = (time.monotonic() + _PROBE_SECONDS, ready)
        return ready


def mark_unavailable(upstream):
    # Do not repeat an agent's tool effects or risk a second charge. The next
    # independent call (or the workflow's bounded retry) can choose a new route.
    if upstream and os.getenv("HANGZHI_MODEL_ROUTE", "auto").strip().lower() in ("", "auto"):
        with _lock:
            _health[upstream] = (time.monotonic() + _PROBE_SECONDS, False)


def select() -> Route:
    if (route := _current.get()) is not None:
        return route
    mode = os.getenv("HANGZHI_MODEL_ROUTE", "auto").strip().lower() or "auto"
    if mode == "deepseek":
        return Route(mode, None, "fixed")
    if mode not in {"auto", "intranet"}:
        return Route(mode, None, "invalid_mode", blocked=True)
    try:
        upstream = config.configured_intranet()
    except (ValueError, OverflowError):
        return Route(mode, None, "invalid_intranet", blocked=mode == "intranet" or not config._deepseek_key())
    if mode == "intranet":
        if not upstream:
            return Route(mode, None, "missing_intranet", blocked=True)
        key = os.getenv("HANGZHI_UPSTREAM_API_KEY", "").strip()
        if not key or key == config._deepseek_key():
            return Route(mode, upstream, "missing_intranet_key", blocked=True)
        return Route(mode, upstream, "fixed")
    if upstream is None:
        return Route(mode, None, "cloud_only")
    key = os.getenv("HANGZHI_UPSTREAM_API_KEY", "").strip()
    cloud_key = config._deepseek_key()
    if not cloud_key:
        return Route(mode, upstream, "intranet_only")
    if not key or key == cloud_key:
        return Route(mode, None, "invalid_intranet_key")
    if os.getenv("HANGZHI_OFFLINE", "").lower() == "true":
        return Route(mode, upstream, "offline", dual=True)
    if _available(upstream, key):
        return Route(mode, upstream, "intranet_ready", dual=True)
    return Route(mode, None, "intranet_unavailable", dual=True)


@contextmanager
def using(route=None):
    route = route or select()
    token = _current.set(route)
    selected = config.route_override.set((route.upstream, route.blocked))
    try:
        yield route
    finally:
        config.route_override.reset(selected)
        _current.reset(token)


def routed(function):
    """Keep model, credential, context and meter consistent for all SDK rounds."""

    @wraps(function)
    async def wrapped(*args, **kwargs):
        with using(await asyncio.to_thread(select)):
            return await function(*args, **kwargs)

    return wrapped

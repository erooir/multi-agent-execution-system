from __future__ import annotations

import ipaddress
import math
import os
import re
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def ledger_path(root: Path = PROJECT_ROOT, *, use_environment=True) -> Path:
    """API, Worker, CLI and the Windows launcher share one installation ledger."""
    explicit = os.getenv("HANGZHI_BUDGET_LEDGER_PATH", "").strip()
    if use_environment and explicit:
        return Path(explicit).expanduser().absolute()
    local = root / ".local"
    pointer = local / "budget-ledger-path.txt"
    try:
        saved = pointer.read_text(encoding="utf-8-sig").strip()
        if saved:
            shared = root / saved
            if shared.is_file():
                return shared
    except (FileNotFoundError, UnicodeError, ValueError):
        pass
    except OSError:
        # A stale pointer may reference an unavailable volume after migration.
        pass
    return local / "budget.sqlite3"


BUDGET_LEDGER_PATH = ledger_path()
DATA_DIR = Path(os.environ.get("WORKBENCH_DATA_DIR", str(PROJECT_ROOT / ".local")))
MODEL_ID = os.environ.get("HANGZHI_MODEL_ID", "deepseek-flash")
PRICED_MODEL_IDS = frozenset({"deepseek-flash", "deepseek-v4-flash"})
BUDGET_LIMIT_CNY = 300.0
DEFAULT_OUTPUT_TOKENS = 8000
MAX_OUTPUT_TOKENS = 8000
MAX_REASONING_TOKENS = 16000  # Shared by reasoning and the final JSON response.
settings = SimpleNamespace(
    DATA_DIR=DATA_DIR,
    data_dir=DATA_DIR,
    MODEL_ID=MODEL_ID,
    BUDGET_LIMIT_CNY=BUDGET_LIMIT_CNY,
    model_id=MODEL_ID,
)


@dataclass(frozen=True)
class IntranetProvider:
    base_url: str
    model: str
    timeout_seconds: float = 180
    max_output_tokens: int = 16000
    temperature: float = 0
    top_p: float = 1
    enable_thinking: bool = False
    max_task_requests: int = 60


route_override: ContextVar[tuple[IntranetProvider | None, bool] | None] = ContextVar(
    "model_override", default=None
)


def intranet_provider() -> IntranetProvider | None:
    override = route_override.get()
    if override is not None:
        return override[0]
    return configured_intranet()


def configured_intranet() -> IntranetProvider | None:
    """Operator-owned numeric address only. DNS and proxy lookups are unnecessary."""
    endpoint = os.environ.get("HANGZHI_UPSTREAM_MODEL_URL", "")
    model = os.environ.get("HANGZHI_UPSTREAM_MODEL_ID", "")
    billing = os.environ.get("HANGZHI_UPSTREAM_BILLING", "")
    if not (endpoint or model or billing or os.environ.get("HANGZHI_UPSTREAM_API_KEY")):
        return None
    if billing != "internal_zero" or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}", model):
        raise ValueError("内网模型必须配置模型标识并显式声明 internal_zero；未核价的付费供应端不予接入")
    url = urlsplit(endpoint)
    try:
        ip = ipaddress.ip_address(url.hostname or "")
        port = url.port
    except ValueError:
        raise ValueError("内网模型地址须为明确的本机或专用网络 IP") from None
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    # A site administrator can opt in to plaintext for one literal endpoint.
    private_ip = any(ip in ipaddress.ip_network(cidr) for cidr in networks)
    pinned_http = (
        private_ip
        and endpoint == os.getenv("HANGZHI_UPSTREAM_HTTP_URL_PIN")
        and endpoint.isascii()
        and endpoint.isprintable()
        and " " not in endpoint
        and "?" not in endpoint
        and "#" not in endpoint
    )
    if (
        not (ip.is_loopback or private_ip)
        or "%" in str(ip)
        or not (url.scheme == "https" or (url.scheme == "http" and (ip.is_loopback or pinned_http)))
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or url.path.rstrip("/") not in {"", "/v1"}
        or port == 0
    ):
        raise ValueError(
            "模型地址须为数字回环或专用网段 IP，使用标准 /v1 地址。跨主机 HTTP 需由站点管理员指定完整地址"
        )
    host = f"[{ip}]" if ip.version == 6 else str(ip)
    authority = f"{host}:{port}" if port else host
    timeout = float(os.environ.get("HANGZHI_UPSTREAM_TIMEOUT_SECONDS", "180"))
    # Self-hosted limits are deployment policy, separate from paid-cloud caps.
    from .resource_limits import context_window

    output = int(os.environ.get("HANGZHI_UPSTREAM_MAX_OUTPUT_TOKENS", "16000"))
    requests = int(os.environ.get("HANGZHI_UPSTREAM_MAX_TASK_REQUESTS", "60"))
    temperature = float(os.environ.get("HANGZHI_UPSTREAM_TEMPERATURE", "0"))
    top_p = float(os.environ.get("HANGZHI_UPSTREAM_TOP_P", "1"))
    thinking = os.environ.get("HANGZHI_UPSTREAM_ENABLE_THINKING", "false").lower()
    if (
        not math.isfinite(timeout)
        or not 1 <= timeout <= 3600
        or not 1 <= output < context_window()
        or not 0 <= requests <= 10000
        or not math.isfinite(temperature)
        or not 0 <= temperature <= 2
        or not math.isfinite(top_p)
        or not 0 < top_p <= 1
        or thinking not in {"true", "false"}
    ):
        raise ValueError("内网模型超时、请求数、输出上限或生成参数无效")
    return IntranetProvider(
        f"{url.scheme}://{authority}/v1",
        model,
        timeout,
        output,
        temperature,
        top_p,
        thinking == "true",
        requests,
    )


_BROWSER_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*$"
)


def allowed_browser_origins() -> tuple[str, ...]:
    """Explicit operator-configured browser origins (e.g. LAN HTTP/HTTPS via Nginx)."""
    raw = os.environ.get("HANGZHI_ALLOWED_ORIGINS", "").strip()
    if not raw:
        return ()
    origins: list[str] = []
    for item in raw.split(","):
        text = item.strip()
        if not text:
            raise ValueError("HANGZHI_ALLOWED_ORIGINS 不能包含空项")
        if not text.isascii() or not text.isprintable() or any(ch.isspace() for ch in text) or "*" in text:
            raise ValueError(
                "HANGZHI_ALLOWED_ORIGINS 仅接受精确的 http(s)://主机[:端口] 地址，不能含通配符或空白"
            )
        parsed = urlsplit(text)
        try:
            port = parsed.port
        except ValueError:
            raise ValueError("HANGZHI_ALLOWED_ORIGINS 端口无效") from None
        hostname = (parsed.hostname or "").lower()
        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or port == 0
        ):
            raise ValueError(
                "HANGZHI_ALLOWED_ORIGINS 仅接受 http(s)://主机[:端口] 格式，不能含路径或查询参数"
            )
        try:
            ip = ipaddress.ip_address(hostname)
        except ValueError:
            if not _BROWSER_HOST_RE.fullmatch(hostname):
                raise ValueError("HANGZHI_ALLOWED_ORIGINS 主机名无效") from None
        else:
            if ip.version != 4 or ip.is_unspecified or ip.is_multicast:
                raise ValueError("HANGZHI_ALLOWED_ORIGINS 仅支持有效 IPv4 地址或域名")
            hostname = str(ip)
        default_port = 80 if parsed.scheme == "http" else 443
        authority = hostname if port in (None, default_port) else f"{hostname}:{port}"
        canonical = f"{parsed.scheme}://{authority}"
        if canonical not in origins:
            origins.append(canonical)
    return tuple(origins)


def allowed_browser_hosts() -> tuple[str, ...]:
    """Hostnames derived from HANGZHI_ALLOWED_ORIGINS for TrustedHostMiddleware."""
    hosts: list[str] = []
    for origin in allowed_browser_origins():
        host = urlsplit(origin).hostname
        if host and host not in hosts:
            hosts.append(host)
    return tuple(hosts)


def get_api_key() -> str | None:
    if (override := route_override.get()) is not None and override[1]:
        return None
    if intranet_provider():
        key = os.environ.get("HANGZHI_UPSTREAM_API_KEY", "").strip()
        if key and key == _deepseek_key():
            raise ValueError("内网端点必须使用独立凭据")
        return key or None
    return _deepseek_key()


def _deepseek_key() -> str | None:
    value = os.environ.get("DEEPSEEK_API_KEY_ZX")
    if value:
        return value.strip()
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return str(winreg.QueryValueEx(key, "DEEPSEEK_API_KEY_ZX")[0]).strip()
        except OSError:
            pass
    return None


def get_settings() -> dict:
    # Retained for the old settings API; importing the gateway does not open legacy data.
    from .resource_limits import task_slots
    from .storage import store

    upstream = intranet_provider()
    saved = store.get("settings", "main") or {}
    limit = float(saved.get("budget_limit_cny", BUDGET_LIMIT_CNY))
    if not math.isfinite(limit) or not 0 < limit <= BUDGET_LIMIT_CNY:
        raise ValueError("预算配置无效，已停止模型调用")
    return {
        "model": upstream.model if upstream else MODEL_ID,
        "base_url": upstream.base_url if upstream else "https://api.deepseek.com",
        "provider": "intranet" if upstream else "deepseek",
        "budget_limit_cny": limit,
        "default_mode": saved.get("default_mode", "live"),
        "max_concurrent_runs": task_slots(),
        "max_output_tokens": min(
            int(
                saved.get(
                    "intranet_max_output_tokens" if upstream else "max_output_tokens",
                    upstream.max_output_tokens if upstream else DEFAULT_OUTPUT_TOKENS,
                )
            ),
            upstream.max_output_tokens if upstream else MAX_OUTPUT_TOKENS,
        ),
        "request_timeout_seconds": upstream.timeout_seconds if upstream else 90,
        "reasoning_max_output_tokens": (
            upstream.max_output_tokens
            if upstream
            else min(int(saved.get("max_output_tokens", MAX_REASONING_TOKENS)), MAX_REASONING_TOKENS)
        ),
        "key_configured": bool(get_api_key()),
        "deployment": "localhost",
        "telemetry_enabled": False,
        "pricing_note": "自部署内网模型：仅计量请求与 Token，不按云模型费率收费。"
        if upstream
        else "按官方高峰单价的2倍保守计账（输入4元/百万token，输出16元/百万token），含安全余量；非账单实扣。",
    }


def save_settings(data: dict) -> dict:
    from .storage import store

    old = get_settings()
    limit = float(data.get("budget_limit_cny", old["budget_limit_cny"]))
    if not 0 < limit <= BUDGET_LIMIT_CNY:
        raise ValueError("累计预算必须大于0且不超过300元，不能通过设置扩大授权额度")
    mode = data.get("default_mode", old["default_mode"])
    if mode not in ("rehearsal", "live"):
        raise ValueError("执行模式不合法")
    output = int(data.get("max_output_tokens", old["max_output_tokens"]))
    upstream = intranet_provider()
    output_limit = upstream.max_output_tokens if upstream else MAX_OUTPUT_TOKENS
    if not 256 <= output <= output_limit:
        raise ValueError(f"单次输出上限为256至{output_limit} tokens")
    saved = store.get("settings", "main") or {}
    output_key = "intranet_max_output_tokens" if upstream else "max_output_tokens"
    store.save(
        "settings",
        {**saved, "id": "main", "budget_limit_cny": limit, "default_mode": mode, output_key: output},
    )
    return get_settings()

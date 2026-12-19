"""Fresh installations, automatic provider selection and isolated failures."""

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.app import config, model_routing
from backend.app import model_gateway as gateway


def test_ledger_selection_survives_move_and_startup_race(tmp_path, monkeypatch):
    monkeypatch.delenv("HANGZHI_BUDGET_LEDGER_PATH", raising=False)
    local = tmp_path / ".local"
    local.mkdir()
    pointer = local / "budget-ledger-path.txt"
    pointer.write_text("missing-install/budget.sqlite3", encoding="utf-8-sig")
    path = config.ledger_path(tmp_path)
    assert path == local / "budget.sqlite3"
    with ThreadPoolExecutor(max_workers=6) as pool:
        ledgers = list(pool.map(gateway.BudgetLedger.open_or_create, [path] * 6))
    rid = ledgers[0].reserve(0.02, "synthetic", "t1")
    ledgers[0].uncertain(rid)
    assert all(ledger.budget()["reserved_cny"] == 0.02 for ledger in ledgers)
    pointer.write_text(str(path), encoding="utf-8-sig")
    assert config.ledger_path(tmp_path) == path
    backup = tmp_path / "explicit.sqlite3"
    monkeypatch.setenv("HANGZHI_BUDGET_LEDGER_PATH", str(backup))
    assert config.ledger_path(tmp_path) == backup
    assert gateway.BudgetLedger.open_or_create(path).budget()["uncertain_count"] == 1


def test_invalid_history_is_not_overwritten_and_can_be_repaired(tmp_path, monkeypatch):
    from backend.app.platform import api

    path = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE unrelated(value text)")
    monkeypatch.setattr(gateway, "BUDGET_LEDGER_PATH", path)
    client = gateway.ModelGateway()
    monkeypatch.setattr(api, "model_gateway", client)
    before = path.read_bytes()
    assert api.budget_view()["available"] is False
    assert client.config_status()["last_successful_call_at"] is None
    assert path.read_bytes() == before
    path.rename(tmp_path / "unrelated.sqlite3")
    assert api.budget_view()["available"] is True


@pytest.fixture
def dual(tmp_path, monkeypatch):
    calls = []
    state = {"status": 200, "model": "qwen-fixture"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers.get("Authorization")))
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": state["model"]}]}).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    for key, value in {
        "HANGZHI_UPSTREAM_MODEL_URL": f"http://127.0.0.1:{server.server_port}/v1",
        "HANGZHI_UPSTREAM_MODEL_ID": "qwen-fixture",
        "HANGZHI_UPSTREAM_BILLING": "internal_zero",
        "HANGZHI_UPSTREAM_API_KEY": "internal-test-key",
        "HANGZHI_OFFLINE": "false",
        "DEEPSEEK_API_KEY_ZX": "synthetic-cloud-key",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HANGZHI_MODEL_ROUTE", raising=False)
    monkeypatch.setattr(gateway, "BUDGET_LEDGER_PATH", tmp_path / "paid.sqlite3")
    monkeypatch.setattr(model_routing, "_health", {})
    try:
        yield gateway.ModelGateway(), state, calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_route_recovery_and_credential_isolation(dual):
    client, state, calls = dual
    with model_routing.using() as route:
        assert client.config_status()["provider"] == "intranet"
        assert config.get_api_key() == "internal-test-key"
        model_routing.mark_unavailable(route.upstream)
        assert client.config_status()["provider"] == "intranet"
        ledger = client.ledger
        rid = ledger.begin_internal(route.upstream.model, "unit", "run", (60, 60, 9000))
        ledger.internal_settle(rid, route.upstream.model, {"prompt_tokens": 30, "completion_tokens": 5})
    with model_routing.using():
        assert client.config_status()["provider"] == "deepseek"
        assert config.get_api_key() == "synthetic-cloud-key"
        assert ledger is client.ledger
        cloud = ledger.reserve(0.1, "unit", "run")
        ledger.uncertain(cloud)
    model_routing._health.clear()
    state["model"] = "unrelated"
    assert client.config_status()["provider"] == "deepseek"
    model_routing._health.clear()
    state["model"] = "qwen-fixture"
    assert client.config_status()["provider"] == "intranet"
    assert client.usage("run")["request_count"] == 2
    assert client.budget()["reserved_cny"] == 0.1
    assert calls == [("/v1/models", "Bearer internal-test-key")] * 3


def test_offline_and_pinned_routes_do_not_probe_or_switch(dual, monkeypatch):
    client, _, calls = dual
    monkeypatch.setenv("HANGZHI_OFFLINE", "true")
    assert client.config_status()["route_reason"] == "offline"
    monkeypatch.setenv("HANGZHI_OFFLINE", "false")
    monkeypatch.setenv("HANGZHI_MODEL_ROUTE", "deepseek")
    assert client.config_status()["provider"] == "deepseek"
    monkeypatch.setenv("HANGZHI_MODEL_ROUTE", "intranet")
    assert client.config_status()["provider"] == "intranet"
    monkeypatch.setenv("HANGZHI_UPSTREAM_API_KEY", "synthetic-cloud-key")
    status = client.config_status()
    assert not status["key_configured"] and status["route_reason"] == "missing_intranet_key"
    monkeypatch.setenv("HANGZHI_UPSTREAM_MODEL_URL", "invalid")
    assert not client.config_status()["key_configured"]
    assert not calls


def test_failed_probe_and_copied_key_never_reach_an_intranet_inference(dual, monkeypatch):
    client, state, calls = dual
    state["status"] = 503
    assert client.config_status()["route_reason"] == "intranet_unavailable"
    monkeypatch.setenv("HANGZHI_UPSTREAM_API_KEY", "synthetic-cloud-key")
    assert client.config_status()["route_reason"] == "invalid_intranet_key"
    assert calls == [("/v1/models", "Bearer internal-test-key")]

"""Deterministic smoke checks for MT5 history snapshot publishing.

This verifier fakes both MetaTrader5 and HTTP so it can run on CI or a
developer machine without an installed terminal, credentials, or network.
"""

from __future__ import annotations

import asyncio
import os
import sys
import types
from collections import namedtuple
from datetime import datetime, timezone


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def assert_equal(actual, expected, message):
    if actual != expected:
        raise AssertionError(f"{message}: expected {expected!r}, got {actual!r}")


AccountInfo = namedtuple("AccountInfo", "login balance equity currency")
Position = namedtuple("Position", "ticket symbol volume time time_msc")
Order = namedtuple("Order", "ticket symbol time_setup time_done")
Deal = namedtuple("Deal", "ticket symbol profit time time_msc")
HistoryOrder = namedtuple("HistoryOrder", "ticket symbol time_setup time_done")


fake_mt5 = types.ModuleType("MetaTrader5")
fake_mt5.calls = []


def account_info():
    fake_mt5.calls.append(("account_info",))
    return AccountInfo(login=90000001, balance=10000.0, equity=10012.5, currency="USD")


def positions_get():
    fake_mt5.calls.append(("positions_get",))
    return (
        Position(
            ticket=1001,
            symbol="XAUUSD",
            volume=0.1,
            time=1710000000,
            time_msc=1710000000123,
        ),
    )


def orders_get():
    fake_mt5.calls.append(("orders_get",))
    return (
        Order(
            ticket=2001,
            symbol="EURUSD",
            time_setup=1710000100,
            time_done=1710000200,
        ),
    )


def history_deals_get(start, end):
    fake_mt5.calls.append(("history_deals_get", start, end))
    return (
        Deal(ticket=3001, symbol="XAUUSD", profit=-5.0, time=1710000300, time_msc=1710000300123),
        Deal(ticket=3002, symbol="XAUUSD", profit=10.0, time=1710000400, time_msc=1710000400123),
        Deal(ticket=3003, symbol="XAUUSD", profit=15.0, time=1710000500, time_msc=1710000500123),
    )


def history_orders_get(start, end):
    fake_mt5.calls.append(("history_orders_get", start, end))
    return (
        HistoryOrder(ticket=4001, symbol="XAUUSD", time_setup=1710000600, time_done=1710000700),
        HistoryOrder(ticket=4002, symbol="XAUUSD", time_setup=1710000800, time_done=1710000900),
        HistoryOrder(ticket=4003, symbol="XAUUSD", time_setup=1710001000, time_done=1710001100),
    )


def last_error():
    return (0, "ok")


fake_mt5.account_info = account_info
fake_mt5.positions_get = positions_get
fake_mt5.orders_get = orders_get
fake_mt5.history_deals_get = history_deals_get
fake_mt5.history_orders_get = history_orders_get
fake_mt5.last_error = last_error
sys.modules["MetaTrader5"] = fake_mt5


class FakeRequestException(Exception):
    pass


class FakeHTTPError(FakeRequestException):
    pass


class FakeResponse:
    status_code = 200

    def __init__(self, payload=None):
        self._payload = payload or {"ok": True}

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self):
        self.headers = {}
        self.calls = []
        fake_requests.sessions.append(self)

    def get(self, url, timeout=None):
        self.calls.append({"method": "GET", "url": url, "timeout": timeout, "headers": dict(self.headers)})
        return FakeResponse([])

    def patch(self, url, json=None, timeout=None):
        self.calls.append(
            {"method": "PATCH", "url": url, "json": json, "timeout": timeout, "headers": dict(self.headers)}
        )
        return FakeResponse()

    def put(self, url, json=None, timeout=None):
        self.calls.append(
            {"method": "PUT", "url": url, "json": json, "timeout": timeout, "headers": dict(self.headers)}
        )
        return FakeResponse()

    def post(self, url, json=None, timeout=None):
        self.calls.append(
            {"method": "POST", "url": url, "json": json, "timeout": timeout, "headers": dict(self.headers)}
        )
        return FakeResponse({"saved": True})

    def close(self):
        self.calls.append({"method": "CLOSE"})


fake_requests = types.ModuleType("requests")
fake_requests.calls = []
fake_requests.sessions = []
fake_requests.exceptions = types.SimpleNamespace(
    RequestException=FakeRequestException,
    HTTPError=FakeHTTPError,
)


def request_post(url, json=None, headers=None, timeout=None):
    fake_requests.calls.append(
        {"method": "POST", "url": url, "json": json, "headers": headers, "timeout": timeout}
    )
    return FakeResponse({"posted": True})


fake_requests.Session = FakeSession
fake_requests.post = request_post
sys.modules["requests"] = fake_requests


from account_history import export_account_history_snapshot, publish_account_history_snapshot  # noqa: E402
from mt5_history_exporter import _ensure_api_base_url, post_snapshot  # noqa: E402
from storage.mongodb_client import MongoDBClient  # noqa: E402


class FakeTrader:
    login = 90000001
    server = "ICMarketsEU-Demo"

    def __init__(self):
        self.connected = False
        self.mt5_times = []

    def _ensure_connection(self):
        self.connected = True

    def _mt5_time(self, value):
        self.mt5_times.append(value)
        return value


class FakeMongo:
    def __init__(self):
        self.calls = []

    def post_history_snapshot(self, account_id, snapshot):
        self.calls.append((account_id, snapshot))
        return True


def verify_dynamic_history_snapshot():
    trader = FakeTrader()
    snapshot = export_account_history_snapshot("backend-account-1", trader, days=7, max_items=2)

    assert_true(trader.connected, "trader connection should be checked before exporting history")
    assert_equal(snapshot["account_id"], "backend-account-1", "snapshot should include backend account id")
    assert_equal(snapshot["login"], 90000001, "snapshot should include MT5 login")
    assert_equal(snapshot["server"], "ICMarketsEU-Demo", "snapshot should include MT5 server")
    assert_equal(snapshot["source"], "mt5-service-history-loop", "snapshot should identify dynamic source")
    assert_equal(snapshot["account_info"]["currency"], "USD", "account info should be serialized")
    assert_equal(len(snapshot["positions"]), 1, "open positions should be included")
    assert_true(snapshot["positions"][0]["time_iso"].endswith("+00:00"), "position epoch time should get UTC ISO")
    assert_true(snapshot["positions"][0]["time_msc_iso"].endswith("+00:00"), "ms epoch should get UTC ISO")
    assert_equal(snapshot["orders"][0]["time_setup_iso"], "2024-03-09T16:01:40+00:00", "order setup ISO")
    assert_equal([deal["ticket"] for deal in snapshot["deals"]], [3002, 3003], "recent deals should be capped")
    assert_equal(
        [order["ticket"] for order in snapshot["history_orders"]],
        [4002, 4003],
        "recent history orders should be capped",
    )
    assert_equal(snapshot["metadata"]["max_items"], 2, "max_items should be recorded")
    assert_equal(snapshot["metadata"]["dropped_deals"], 1, "dropped deal count should be recorded")
    assert_equal(
        snapshot["metadata"]["dropped_history_orders"],
        1,
        "dropped history order count should be recorded",
    )
    assert_true(
        isinstance(trader.mt5_times[0], datetime) and trader.mt5_times[0].tzinfo == timezone.utc,
        "MT5 time range should be timezone-aware",
    )


async def verify_async_publish():
    mongo = FakeMongo()
    success = await publish_account_history_snapshot(
        "backend-account-2",
        FakeTrader(),
        mongo,
        days=1,
        max_items=1,
    )

    assert_true(success, "publish should return backend success")
    assert_equal(mongo.calls[0][0], "backend-account-2", "publish should use backend account id")
    assert_equal(len(mongo.calls[0][1]["deals"]), 1, "publish should honor max_items")


def verify_exporter_post_helpers():
    assert_equal(
        _ensure_api_base_url("https://db.tradingpal.eu"),
        "https://db.tradingpal.eu/api",
        "root URL should gain /api",
    )
    assert_equal(
        _ensure_api_base_url("https://db.tradingpal.eu/api"),
        "https://db.tradingpal.eu/api",
        "API URL should not double-prefix",
    )

    result = post_snapshot(
        "https://db.tradingpal.eu/",
        "backend-account-3",
        {"deals": []},
        api_token="unit-token",
    )
    assert_equal(result, {"posted": True}, "post_snapshot should return backend JSON")
    call = fake_requests.calls[-1]
    assert_equal(
        call["url"],
        "https://db.tradingpal.eu/api/agents/history/backend-account-3/snapshots",
        "post_snapshot should target agent history endpoint",
    )
    assert_equal(call["headers"], {"Authorization": "Bearer unit-token"}, "post_snapshot should pass bearer token")
    assert_equal(call["timeout"], 30, "post_snapshot should use bounded timeout")


def verify_mongodb_client_history_post():
    os.environ["API_BEARER_TOKEN"] = "client-token"
    client = MongoDBClient("https://db.tradingpal.eu/api/")

    assert_equal(client.server_url, "https://db.tradingpal.eu", "client should normalize backend root")
    assert_equal(
        client.session.headers["Authorization"],
        "Bearer client-token",
        "client should install bearer token header",
    )

    success = client.post_history_snapshot("backend-account-4", {"history_orders": []})
    assert_true(success, "post_history_snapshot should return True on 2xx")
    call = client.session.calls[-1]
    assert_equal(
        call["url"],
        "https://db.tradingpal.eu/api/agents/history/backend-account-4/snapshots",
        "MongoDBClient should post to agent history endpoint",
    )
    assert_equal(call["json"], {"history_orders": []}, "MongoDBClient should pass snapshot JSON")
    assert_equal(call["timeout"], 60, "MongoDBClient should use history timeout")
    assert_equal(call["headers"]["Authorization"], "Bearer client-token", "session headers should include auth")
    os.environ.pop("API_BEARER_TOKEN", None)


def main():
    verify_dynamic_history_snapshot()
    asyncio.run(verify_async_publish())
    verify_exporter_post_helpers()
    verify_mongodb_client_history_post()
    print("MetaTraderProcesses history snapshot smoke OK")


if __name__ == "__main__":
    main()

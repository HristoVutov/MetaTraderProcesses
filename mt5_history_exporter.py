"""Export MT5 account history for local AI agents.

This script intentionally keeps credentials out of source control. Pass them through
environment variables or command-line arguments, then optionally post the snapshot
to the backend agent history endpoint.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional

try:
    import requests
except ImportError as exc:  # pragma: no cover
    raise SystemExit("requests package is required: pip install requests") from exc

mt5 = None


def _ensure_api_base_url(url: str) -> str:
    normalized = (url or "").rstrip("/")
    if not normalized.endswith("/api"):
        normalized = f"{normalized}/api"
    return normalized


def _load_mt5():
    global mt5
    if mt5 is not None:
        return mt5

    try:
        import MetaTrader5 as loaded_mt5
    except ImportError as exc:  # pragma: no cover - depends on Windows MT5 runtime
        raise SystemExit("MetaTrader5 package is required: pip install MetaTrader5") from exc

    mt5 = loaded_mt5
    return mt5


def _to_jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if hasattr(value, "_asdict"):
        return {key: _to_jsonable(item) for key, item in value._asdict().items()}
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_jsonable(item) for item in value]
    return str(value)


def _time_from_epoch_fields(items: Iterable[Dict[str, Any]]) -> list[Dict[str, Any]]:
    payload = []
    for item in items:
        converted = dict(item)
        for key in ("time", "time_msc", "time_setup", "time_done"):
            raw = converted.get(key)
            if isinstance(raw, (int, float)) and raw > 0:
                if key.endswith("_msc"):
                    converted[f"{key}_iso"] = datetime.fromtimestamp(raw / 1000, timezone.utc).isoformat()
                else:
                    converted[f"{key}_iso"] = datetime.fromtimestamp(raw, timezone.utc).isoformat()
        payload.append(converted)
    return payload


def connect(
    login: int,
    password: str,
    server: str,
    path: Optional[str] = None,
    timeout_ms: int = 60000,
) -> None:
    mt5_client = _load_mt5()
    if path:
        initialized = mt5_client.initialize(path, login=login, password=password, server=server, timeout=timeout_ms)
    else:
        initialized = mt5_client.initialize(login=login, password=password, server=server, timeout=timeout_ms)
    if initialized:
        return

    code, message = mt5_client.last_error()
    raise RuntimeError(f"MetaTrader5 initialize failed ({code}): {message}")


def export_history(days: int) -> Dict[str, Any]:
    mt5_client = _load_mt5()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)

    account_info = mt5_client.account_info()
    if account_info is None:
        code, message = mt5_client.last_error()
        raise RuntimeError(f"MetaTrader5 account_info failed ({code}): {message}")

    positions = mt5_client.positions_get() or ()
    orders = mt5_client.orders_get() or ()
    deals = mt5_client.history_deals_get(start, now) or ()
    history_orders = mt5_client.history_orders_get(start, now) or ()

    return {
        "captured_at": now.isoformat(),
        "range": {
            "from": start.isoformat(),
            "to": now.isoformat(),
            "days": days,
        },
        "account_info": _to_jsonable(account_info),
        "positions": _time_from_epoch_fields(_to_jsonable(positions)),
        "orders": _time_from_epoch_fields(_to_jsonable(orders)),
        "deals": _time_from_epoch_fields(_to_jsonable(deals)),
        "history_orders": _time_from_epoch_fields(_to_jsonable(history_orders)),
        "metadata": {
            "exporter": "mt5_history_exporter",
        },
    }


def post_snapshot(
    api_base_url: str,
    account_id: str,
    snapshot: Dict[str, Any],
    api_token: Optional[str] = None,
) -> Dict[str, Any]:
    url = f"{_ensure_api_base_url(api_base_url)}/agents/history/{account_id}/snapshots"
    headers = {"Authorization": f"Bearer {api_token}"} if api_token else None
    response = requests.post(url, json=snapshot, headers=headers, timeout=30)
    response.raise_for_status()
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser(description="Export MT5 account history as JSON.")
    parser.add_argument("--login", type=int, default=os.getenv("MT5_LOGIN"))
    parser.add_argument("--password", default=os.getenv("MT5_PASSWORD"))
    parser.add_argument("--server", default=os.getenv("MT5_SERVER"))
    parser.add_argument("--path", default=os.getenv("MT5_PATH"))
    parser.add_argument("--days", type=int, default=int(os.getenv("MT5_HISTORY_DAYS", "90")))
    parser.add_argument("--timeout-ms", type=int, default=int(os.getenv("MT5_TIMEOUT_MS", "60000")))
    parser.add_argument("--api-base-url", default=os.getenv("API_BASE_URL"))
    parser.add_argument("--account-id", default=os.getenv("TRADING_ACCOUNT_ID"))
    parser.add_argument("--api-token", default=os.getenv("API_BEARER_TOKEN") or os.getenv("AGENT_API_TOKEN"))
    parser.add_argument("--output", default=None, help="Optional JSON file path.")
    args = parser.parse_args()

    if not args.login or not args.password or not args.server:
        raise SystemExit("MT5 login, password, and server are required.")
    if args.days <= 0:
        raise SystemExit("MT5 history days must be greater than zero.")

    connect(args.login, args.password, args.server, args.path, args.timeout_ms)
    try:
        snapshot = export_history(args.days)
        snapshot["login"] = args.login
        snapshot["server"] = args.server
        snapshot["source"] = "local-mt5-exporter"

        if args.output:
            with open(args.output, "w", encoding="utf-8") as handle:
                json.dump(snapshot, handle, indent=2, default=str)

        if args.api_base_url and args.account_id:
            result = post_snapshot(args.api_base_url, args.account_id, snapshot, args.api_token)
            print(json.dumps(result, indent=2, default=str))
        else:
            print(json.dumps(snapshot, indent=2, default=str))
    finally:
        _load_mt5().shutdown()


if __name__ == "__main__":
    main()

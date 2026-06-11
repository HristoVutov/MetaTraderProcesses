# MetaTrader Processes - Standalone MT5 Trading Service

A standalone service for managing MetaTrader 5 terminals and executing trades based on WebSocket signals from the database.

## 📋 Overview

This service provides a complete MT5 trading solution that:
- ✅ Connects to MongoDB to load trading accounts
- ✅ Connects to WebSocket server to receive trade signals
- ✅ Manages MT5 terminals for each trading account
- ✅ Executes trades based on signals
- ✅ Updates account statistics to MongoDB every 60 seconds
- ✅ Automatically refreshes MT5 settings from MongoDB
- ✅ Handles multiple trading accounts simultaneously

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                  MetaTrader Processes Service                │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │   MongoDB    │    │  WebSocket   │    │  MT5 Manager │  │
│  │   Client     │◄───┤    Client    │◄───┤              │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│         │                    │                    │          │
│         │                    │                    │          │
│         ▼                    ▼                    ▼          │
│  ┌──────────────────────────────────────────────────────┐  │
│  │              Account Management                       │  │
│  │  • Load accounts from MongoDB                        │  │
│  │  • Create MT5 traders for each account               │  │
│  │  • Manage MT5 terminal paths                         │  │
│  └──────────────────────────────────────────────────────┘  │
│         │                    │                    │          │
│         ▼                    ▼                    ▼          │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Stats Update │    │   Signal     │    │  MT5 Trader  │  │
│  │   (60s)      │    │  Executor    │    │  (per acct)  │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│                                                               │
└─────────────────────────────────────────────────────────────┘
         │                      │                      │
         ▼                      ▼                      ▼
   MongoDB Server      WebSocket Server         MT5 Terminals
```

## 📁 Project Structure

```
MetaTraderProcesses/
├── __init__.py                 # Package initialization
├── main.py                     # Main entry point
├── config.py                   # Configuration management
├── mt5_manager.py              # MT5 terminal path management
├── websocket_client.py         # WebSocket client for signals
├── signal_executor.py          # Trade signal execution
├── account_stats.py            # Account statistics collection
├── models.py                   # Data models (TradeSignal, etc.)
├── utils/                      # Utility functions
│   ├── __init__.py
│   └── formatting.py           # Formatting helpers
├── mt5/                        # MT5 trading core
│   ├── __init__.py
│   ├── trader.py               # Main MT5Trader class
│   ├── order_execution_mixin.py
│   ├── data_mixin.py
│   ├── order_mixin.py
│   ├── constants.py
│   └── utils.py
└── README.md                   # This file
```

## 🚀 Getting Started

### Prerequisites

1. **Python 3.8+** installed
2. **MetaTrader 5** installed
3. **MongoDB server** running (or access to remote MongoDB)
4. **WebSocket server** running on port 3000
5. **MT5 Base Terminal** folder at `C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase`

### Installation

1. Install required Python packages:

```bash
pip install MetaTrader5 websockets requests psutil
```

2. Configure environment variables in `.env`:

```env
# MongoDB Configuration
MONGODB_SERVER_URL=https://db.tradingpal.eu
API_BASE_URL=https://db.tradingpal.eu
API_BEARER_TOKEN=<same_token_if_backend_auth_is_enabled>

# WebSocket Configuration
WS_SERVER_URL=wss://db.tradingpal.eu

# MT5 Terminal Configuration
MT5_BASE_PATH=C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase
MT5_TERMINAL_BASE_NAME=C:\Users\vutov\Documents\TraderPal\MT5 Terminal

# Service Configuration (optional)
STATS_UPDATE_INTERVAL=60.0
WS_RECONNECT_DELAY=5.0
WS_PING_INTERVAL=30.0
```

`MONGODB_SERVER_URL` and service `API_BASE_URL` can be provided with or without a trailing `/api`; the service normalizes either form to the backend root.

3. Ensure trading accounts are configured in MongoDB with:
   - `id`: Account ID
   - `enabled`: true
   - `mt5_login_info`: { login, password, server }
   - `mt5_settings`: { volume, deviation, magic, etc. }

### Running the Service

```bash
python MetaTraderProcesses/main.py
```

Or from the project root:

```bash
python -m MetaTraderProcesses.main
```

### Export Trading History for Agents

Use `mt5_history_exporter.py` on a Windows machine with MetaTrader 5 installed to push account history snapshots into the backend:

```powershell
$env:MT5_LOGIN="<mt5_login>"
$env:MT5_PASSWORD="<password>"
$env:MT5_SERVER="ICMarketsEU-Demo"
$env:API_BASE_URL="https://db.tradingpal.eu/api"
$env:TRADING_ACCOUNT_ID="<backend_account_id>"
# Optional, when the backend is protected:
# $env:API_BEARER_TOKEN="<bearer_token>"
python mt5_history_exporter.py --days 180
```

The exporter reads account info, open positions/orders, historical deals, and historical orders. It posts to `/api/agents/history/:accountId/snapshots` when `API_BASE_URL` and `TRADING_ACCOUNT_ID` are set, or prints JSON when they are not.
The exporter also accepts `API_BASE_URL` with or without `/api`.

The running MT5 service also publishes history snapshots dynamically for every active account. Control it with:

```env
MT5_HISTORY_SNAPSHOT_ENABLED=true
MT5_HISTORY_SNAPSHOT_INTERVAL=3600
MT5_HISTORY_DAYS=90
MT5_HISTORY_MAX_ITEMS=2000
```

Snapshots include account info, open positions, open orders, recent deals, and recent historical orders. `MT5_HISTORY_MAX_ITEMS` limits deals and historical orders per snapshot so MongoDB documents do not grow without bounds.

You can smoke-test the history payload and backend POST wiring without a live MT5 terminal:

```powershell
python verify_history_snapshot_payloads.py
```

That check fakes MT5 and HTTP, then verifies snapshot shape, UTC ISO timestamp fields, history item limits, `/api/agents/history/:accountId/snapshots` paths, and bearer-token headers.

## 🔧 Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `MONGODB_SERVER_URL` | MongoDB server URL | **Required** |
| `API_BASE_URL` | Backend base URL for status/error REST updates; root or `/api` form accepted | `MONGODB_SERVER_URL` |
| `WS_SERVER_URL` | WebSocket server URL | `ws://localhost:3000` |
| `MT5_BASE_PATH` | Base MT5 terminal folder | `C:\Users\{user}\Documents\TraderPal\MT5 TerminalBase` |
| `MT5_TERMINAL_BASE_NAME` | Base name for MT5 terminals | `C:\Users\{user}\Documents\TraderPal\MT5 Terminal` |
| `STATS_UPDATE_INTERVAL` | Stats update interval (seconds) | `60.0` |
| `WS_RECONNECT_DELAY` | WebSocket reconnect delay (seconds) | `5.0` |
| `WS_PING_INTERVAL` | WebSocket ping interval (seconds) | `30.0` |
| `MT5_HISTORY_SNAPSHOT_ENABLED` | Publish dynamic MT5 history snapshots for agent analysis | `true` |
| `MT5_HISTORY_SNAPSHOT_INTERVAL` | History snapshot interval (seconds) | `3600.0` |
| `MT5_HISTORY_DAYS` | Lookback window for deals/history orders | `90` |
| `MT5_HISTORY_MAX_ITEMS` | Max deals/history orders per snapshot | `2000` |
| `API_BEARER_TOKEN` | Bearer token for protected backend REST calls and WebSocket registration | Empty |
| `SCALPING_LOG_LEVEL` | Logging level | `INFO` |

### MongoDB Account Configuration

Each trading account in MongoDB should have the following structure:

```json
{
  "id": "account_123",
  "name": "My Trading Account",
  "enabled": true,
  "mt5_login_info": {
    "login": 12345678,
    "password": "password123",
    "server": "MetaQuotes-Demo"
  },
  "mt5_settings": {
    "volume": 0.01,
    "deviation": 20,
    "magic": 123456,
    "market_threshold_points": 5.0,
    "entry_tolerance": 0.5,
    "market_entry_abs_tolerance": 2.0,
    "better_entry_max_ratio": 0.5,
    "pending_order_expiration_minutes": 60,
    "trailing_threshold_buffer_points": 5.0,
    "open_trailing_step": 10.0,
    "refreshSettings": false
  }
}
```

## 📡 WebSocket Integration

The service uses **Admin Registration (Method 2)** to register multiple accounts at once.

### Connection Flow

1. Service connects to WebSocket server at `ws://localhost:3000`
2. Service sends registration message:
   ```json
   {
     "type": "register_accounts",
     "account_ids": ["account_1", "account_2", "account_3"]
   }
   ```
3. Server responds with confirmation:
   ```json
   {
     "type": "registered",
     "account_ids": ["account_1", "account_2", "account_3"]
   }
   ```
4. Service receives trade signals:
   ```json
   {
     "type": "trade_signal",
     "account_id": "account_1",
     "signal": {
       "pair": "XAUUSD",
       "entry": 2650.50,
       "stop_loss": 2645.00,
       "take_profit": [2655.00, 2660.00, 2665.00],
       "direction": "BUY"
     }
   }
   ```

### Heartbeat

The service sends ping messages every 30 seconds:

```json
{
  "type": "ping"
}
```

Server responds with:

```json
{
  "type": "pong"
}
```

## 🔄 Account Statistics

The service updates account statistics to MongoDB every 60 seconds:

- `balance`: Account balance
- `equity`: Account equity
- `margin`: Used margin
- `free_margin`: Free margin
- `margin_level`: Margin level percentage

## 🔧 MT5 Terminal Management

### Auto-Creation Logic

The service automatically creates MT5 terminal folders for each trading account:

1. Checks if account already has an assigned terminal
2. If not, finds the next available terminal number
3. Copies the base terminal from `MT5_BASE_PATH` to `MT5_TERMINAL_BASE_NAME{counter}`
4. Returns the path to `terminal64.exe` (or `terminal.exe`)

Example:
- Base: `C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase`
- Account 1: `C:\Users\vutov\Documents\TraderPal\MT5 Terminal1`
- Account 2: `C:\Users\vutov\Documents\TraderPal\MT5 Terminal2`
- Account 3: `C:\Users\vutov\Documents\TraderPal\MT5 Terminal3`

### Terminal Cleanup

On startup, the service closes all existing MT5 terminals to ensure a clean state.

## 📝 Logging

The service logs all important events:

- ✅ Account initialization
- ✅ MT5 connection status
- ✅ WebSocket connection status
- ✅ Trade signal execution
- ✅ Account statistics updates
- ✅ Settings refresh
- ❌ Errors and exceptions

Example log output:

```
2025-11-02 19:00:00 - MetaTraderProcesses.main - INFO - Initializing MetaTrader service...
2025-11-02 19:00:01 - MetaTraderProcesses.main - INFO - Closed 3 existing MT5 terminal(s)
2025-11-02 19:00:02 - MetaTraderProcesses.main - INFO - Found 5 trading account(s)
2025-11-02 19:00:03 - MetaTraderProcesses.mt5.trader - INFO - Connected to MetaTrader 5 terminal (build 4340)
2025-11-02 19:00:04 - MetaTraderProcesses.main - INFO - ✓ Initialized 5 MT5 trader(s)
2025-11-02 19:00:05 - MetaTraderProcesses.websocket_client - INFO - ✓ Connected to WebSocket server
2025-11-02 19:00:06 - MetaTraderProcesses.websocket_client - INFO - ✓ Registered 5 accounts
2025-11-02 19:01:00 - MetaTraderProcesses.account_stats - INFO - ✓ Updated account stats for account_1
```

## 🛠️ Troubleshooting

### Service won't start

- Check that MongoDB server is accessible
- Check that WebSocket server is running on port 3000
- Check that MT5 base terminal exists at `MT5_BASE_PATH`
- Check that trading accounts are configured in MongoDB

### MT5 connection fails

- Verify MT5 login credentials in MongoDB
- Check that MT5 server is accessible
- Check that MT5 terminal is not already running

### WebSocket connection fails

- Verify WebSocket server is running on port 3000
- Check firewall settings
- Check WebSocket server logs

### No trade signals received

- Verify accounts are registered with WebSocket server
- Check WebSocket server logs
- Verify signal format matches expected structure

## 📚 Related Files

- **Original bot code**: `bot/` directory (unchanged)
- **MongoDB client**: `bot/storage/mongodb_client.py`
- **Environment config**: `.env`

## 🔐 Security Notes

- MT5 credentials are stored in MongoDB (not in code)
- WebSocket connection is local by default (`ws://localhost:3000`)
- For production, use secure WebSocket (`wss://`) with authentication

## 📄 License

This is part of the TelegramTradingBot project.

---

**Last Updated:** 2025-11-02  
**Version:** 1.0.0


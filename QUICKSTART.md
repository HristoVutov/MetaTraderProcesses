# MetaTrader Processes - Quick Start Guide

Get the standalone MT5 trading service up and running in 5 minutes!

## 🚀 Quick Start

### Step 1: Install Dependencies

```bash
pip install MetaTrader5 websockets requests psutil
```

### Step 2: Verify Configuration

Check that `.env` file has these settings:

```env
MONGODB_SERVER_URL=https://db.tradingpal.eu
WS_SERVER_URL=ws://localhost:3000
MT5_BASE_PATH=C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase
MT5_TERMINAL_BASE_NAME=C:\Users\vutov\Documents\TraderPal\MT5 Terminal
```

### Step 3: Ensure Prerequisites

✅ **MongoDB server** is accessible at `https://db.tradingpal.eu`  
✅ **WebSocket server** is running on `ws://localhost:3000`  
✅ **MT5 Base Terminal** exists at `C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase`  
✅ **Trading accounts** are configured in MongoDB with:
   - `id`: Account ID
   - `enabled`: true
   - `mt5_login_info`: { login, password, server }
   - `mt5_settings`: { volume, deviation, magic, etc. }

### Step 4: Run the Service

```bash
python MetaTraderProcesses/main.py
```

Or:

```bash
python -m MetaTraderProcesses.main
```

### Step 5: Verify It's Working

You should see logs like:

```
2025-11-02 19:00:00 - MetaTraderProcesses.main - INFO - Initializing MetaTrader service...
2025-11-02 19:00:01 - MetaTraderProcesses.main - INFO - Closed 3 existing MT5 terminal(s)
2025-11-02 19:00:02 - MetaTraderProcesses.main - INFO - Found 5 trading account(s)
2025-11-02 19:00:03 - MetaTraderProcesses.mt5.trader - INFO - Connected to MetaTrader 5 terminal (build 4340)
2025-11-02 19:00:04 - MetaTraderProcesses.main - INFO - ✓ Initialized 5 MT5 trader(s)
2025-11-02 19:00:05 - MetaTraderProcesses.websocket_client - INFO - ✓ Connected to WebSocket server
2025-11-02 19:00:06 - MetaTraderProcesses.websocket_client - INFO - ✓ Registered 5 accounts
```

---

## 📡 Testing Trade Signals

### Send a Test Signal via WebSocket

Connect to the WebSocket server and send:

```json
{
  "type": "trade_signal",
  "account_id": "your_account_id",
  "signal": {
    "pair": "XAUUSD",
    "entry": 2650.50,
    "stop_loss": 2645.00,
    "take_profit": [2655.00, 2660.00, 2665.00],
    "direction": "BUY"
  }
}
```

### Expected Response

The service will:
1. ✅ Receive the signal
2. ✅ Execute the trade on MT5
3. ✅ Log the execution details
4. ✅ Persist trade state to MongoDB

You should see logs like:

```
2025-11-02 19:05:00 - MetaTraderProcesses.websocket_client - INFO - 📨 Received trade signal for account your_account_id
2025-11-02 19:05:01 - MetaTraderProcesses.signal_executor - INFO - ✓ Signal executed for your_account_id
2025-11-02 19:05:01 - MetaTraderProcesses.signal_executor - INFO - Symbol: XAUUSD
2025-11-02 19:05:01 - MetaTraderProcesses.signal_executor - INFO - Direction: BUY
2025-11-02 19:05:01 - MetaTraderProcesses.signal_executor - INFO - Entry: 2650.50
2025-11-02 19:05:01 - MetaTraderProcesses.signal_executor - INFO - MT5 Response: SUCCESS
```

---

## 🔧 Troubleshooting

### Service won't start

**Problem:** Service fails to start

**Solutions:**
1. Check MongoDB server is accessible:
   ```bash
   curl https://db.tradingpal.eu/health
   ```
2. Check WebSocket server is running:
   ```bash
   # In another terminal
   netstat -an | findstr :3000
   ```
3. Check MT5 base terminal exists:
   ```bash
   dir "C:\Users\vutov\Documents\TraderPal\MT5 TerminalBase"
   ```

### No accounts found

**Problem:** "No trading accounts found in MongoDB"

**Solutions:**
1. Check MongoDB has accounts:
   ```bash
   curl https://db.tradingpal.eu/api/accounts
   ```
2. Ensure accounts have `enabled: true`
3. Ensure accounts have MT5 credentials

### MT5 connection fails

**Problem:** "Failed to connect to MT5"

**Solutions:**
1. Verify MT5 login credentials in MongoDB
2. Check MT5 server is accessible
3. Check MT5 terminal is not already running
4. Check MT5 base terminal is valid

### WebSocket connection fails

**Problem:** "Failed to connect to WebSocket server"

**Solutions:**
1. Verify WebSocket server is running on port 3000
2. Check firewall settings
3. Check WebSocket server logs
4. Try connecting manually:
   ```bash
   # Using wscat (install with: npm install -g wscat)
   wscat -c ws://localhost:3000
   ```

### No trade signals received

**Problem:** Service is running but no signals are received

**Solutions:**
1. Verify accounts are registered with WebSocket server
2. Check WebSocket server logs
3. Send a test signal manually
4. Verify signal format matches expected structure

---

## 📊 Monitoring

### Check Service Status

The service logs important events:

- ✅ Account initialization
- ✅ MT5 connection status
- ✅ WebSocket connection status
- ✅ Trade signal execution
- ✅ Account statistics updates
- ❌ Errors and exceptions

### Check Account Statistics

Account stats are updated to MongoDB every 60 seconds. You can check them via:

```bash
curl https://db.tradingpal.eu/api/accounts/{account_id}
```

Look for the `stats` field:

```json
{
  "id": "account_123",
  "stats": {
    "balance": 10000.00,
    "equity": 10050.00,
    "margin": 100.00,
    "free_margin": 9950.00,
    "margin_level": 10050.00
  }
}
```

### Check MT5 Terminals

The service creates MT5 terminal folders:

```
C:\Users\vutov\Documents\TraderPal\MT5 Terminal1
C:\Users\vutov\Documents\TraderPal\MT5 Terminal2
C:\Users\vutov\Documents\TraderPal\MT5 Terminal3
...
```

Each account gets its own terminal folder.

---

## 🛑 Stopping the Service

Press `Ctrl+C` to stop the service gracefully.

The service will:
1. ✅ Stop WebSocket client
2. ✅ Cancel stats update tasks
3. ✅ Close connections
4. ✅ Log shutdown complete

---

## 📚 Next Steps

- Read the full documentation: [README.md](README.md)
- Check the extraction summary: [EXTRACTION_SUMMARY.md](../EXTRACTION_SUMMARY.md)
- Configure additional accounts in MongoDB
- Set up monitoring and alerting
- Deploy to production server

---

## 🆘 Need Help?

- Check the logs for error messages
- Review the [README.md](README.md) for detailed documentation
- Check the [EXTRACTION_SUMMARY.md](../EXTRACTION_SUMMARY.md) for architecture details

---

**Happy Trading! 🚀**


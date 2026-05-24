"""MetaTrader Processes - Standalone MT5 Trading Service.

This package provides a standalone service for managing MetaTrader 5 terminals
and executing trades based on WebSocket signals from the database.

Key Components:
- mt5_manager: MT5 terminal path management and process control
- mt5_trader: Core MT5 trading functionality
- account_stats: Account statistics collection and reporting
- signal_executor: Trade signal execution logic
- websocket_client: WebSocket client for receiving trade signals
- main: Entry point for the standalone service
"""

__version__ = "1.0.0"

__all__ = [
    "mt5_manager",
    "mt5_trader",
    "account_stats",
    "signal_executor",
    "websocket_client",
]


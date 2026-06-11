"""WebSocket client for receiving trade signals from the server.

This module handles:
- Connecting to the WebSocket server
- Registering multiple trading accounts (Admin Registration - Method 2)
- Receiving trade signals
- Routing signals to the signal executor
- Heartbeat/ping-pong to keep connection alive
"""

import asyncio
import json
import logging
from typing import Any, Callable, Dict, List, Optional, Set

try:
    import websockets
    from websockets.client import WebSocketClientProtocol
    WEBSOCKETS_AVAILABLE = True
except ImportError:
    WEBSOCKETS_AVAILABLE = False
    logging.warning("websockets not available - install with: pip install websockets")

try:
    from MetaTraderProcesses.models import TradeSignal
except ModuleNotFoundError:
    from models import TradeSignal

logger = logging.getLogger(__name__)


def _format_price(value: Optional[float]) -> str:
    """Format price values for log output."""
    if value is None:
        return "n/a"
    text = f"{value:.5f}"
    trimmed = text.rstrip("0").rstrip(".")
    return trimmed or "0"


def _summarize_signal(signal: TradeSignal) -> str:
    """Return a compact summary string for a trade signal."""
    direction = (signal.direction or "").strip().upper() or "N/A"
    take_profit_values = [
        _format_price(level)
        for level in signal.take_profit
        if level is not None
    ]
    take_profit = ",".join(take_profit_values) if take_profit_values else "n/a"
    return (
        f"pair={signal.pair} direction={direction} "
        f"entry={_format_price(signal.entry)} stop={_format_price(signal.stop_loss)} "
        f"tp={take_profit}"
    )


class WebSocketClient:
    """WebSocket client for receiving trade signals."""

    def __init__(
        self,
        server_url: str,
        account_ids: List[str],
        on_signal_callback: Optional[Callable[[str, TradeSignal], Any]] = None,
        on_close_callback: Optional[Callable[[str, int], Any]] = None,
        on_half_close_callback: Optional[Callable[[str, int, float], Any]] = None,
        on_auto_close_callback: Optional[Callable[[str, int], Any]] = None,
        on_move_sl_callback: Optional[Callable[[str, int, float], Any]] = None,
        on_state_change_callback: Optional[Callable[[str, str], Any]] = None,
        reconnect_delay: float = 5.0,
        ping_interval: float = 30.0,
        api_token: Optional[str] = None,
    ):
        """
        Initialize WebSocket client.

        Args:
            server_url: WebSocket server URL (e.g., ws://localhost:3000)
            account_ids: List of trading account IDs to register
            on_signal_callback: Callback function to handle incoming signals (account_id, signal)
            on_close_callback: Callback function to handle close signals (account_id, order_ticket)
            on_half_close_callback: Callback function to handle half close signals (account_id, order_ticket, volume)
            on_auto_close_callback: Callback function to handle automatic close events (account_id, order_ticket)
            on_move_sl_callback: Callback function to handle move stop loss signals (account_id, ticket, stop_loss)
            on_state_change_callback: Callback function to handle account state changes (account_id, new_state)
            reconnect_delay: Delay in seconds before reconnecting after disconnect
            ping_interval: Interval in seconds for sending ping messages
            api_token: Optional bearer token for protected WebSocket registration
        """
        if not WEBSOCKETS_AVAILABLE:
            raise RuntimeError("websockets library not installed. Install with: pip install websockets")

        self.server_url = server_url
        self.account_ids = account_ids
        self.on_signal_callback = on_signal_callback
        self.on_close_callback = on_close_callback
        self.on_half_close_callback = on_half_close_callback
        self.on_auto_close_callback = on_auto_close_callback
        self.on_move_sl_callback = on_move_sl_callback
        self.on_state_change_callback = on_state_change_callback
        self.reconnect_delay = reconnect_delay
        self.ping_interval = ping_interval
        self.api_token = api_token

        self._ws: Optional[WebSocketClientProtocol] = None
        self._running = False
        self._registered_accounts: Set[str] = set()
        self._ping_task: Optional[asyncio.Task] = None
        self._receive_task: Optional[asyncio.Task] = None

    async def connect(self) -> None:
        """Connect to the WebSocket server and register accounts."""
        if not WEBSOCKETS_AVAILABLE:
            raise RuntimeError("websockets library not installed")

        try:
            logger.info("Connecting to WebSocket server at %s...", self.server_url)
            self._ws = await websockets.connect(self.server_url, open_timeout=30.0)
            logger.info("Connected to WebSocket server")

            # Register all accounts using Admin Registration (Method 2)
            await self._register_accounts()

            logger.info("WebSocket client ready")

        except Exception as error:
            logger.exception("Failed to connect to WebSocket server: %s", error)
            raise

    async def _register_accounts(self) -> None:
        """Register all trading accounts with the server (Admin Registration - Method 2)."""
        if not self._ws:
            raise RuntimeError("WebSocket not connected")

        try:
            # Send registration message for all accounts
            registration_message = {
                "type": "register_accounts",
                "account_ids": self.account_ids
            }
            if self.api_token:
                registration_message["apiToken"] = self.api_token

            await self._ws.send(json.dumps(registration_message))
            logger.info(
                "Sent registration for %d account(s): %s",
                len(self.account_ids),
                ", ".join(self.account_ids),
            )

            # Wait for confirmation
            response = await self._ws.recv()
            response_data = json.loads(response)

            # Accept both 'registered' and 'accounts_registered' response types
            response_type = response_data.get("type")
            if response_type in ("registered", "accounts_registered"):
                # Try both field names: 'account_ids' and 'accountIds'
                registered_ids = response_data.get("account_ids") or response_data.get("accountIds", [])
                self._registered_accounts = set(registered_ids)
                logger.info(
                    "Registered %d account(s): %s",
                    len(registered_ids),
                    ", ".join(str(item) for item in registered_ids),
                )
            else:
                logger.warning("Unexpected registration response: %s", response_data)

        except Exception as error:
            logger.exception("Failed to register accounts: %s", error)
            raise

    async def _send_ping(self) -> None:
        """Send periodic ping messages to keep connection alive."""
        while self._running and self._ws:
            try:
                await asyncio.sleep(self.ping_interval)

                if self._ws:
                    try:
                        ping_message = {"type": "ping"}
                        await self._ws.send(json.dumps(ping_message))
                        logger.debug("Sent ping to WebSocket server")
                    except Exception as send_error:
                        logger.warning("Failed to send ping (connection may be closed): %s", send_error)
                        break

            except Exception as error:
                logger.warning("Failed to send ping: %s", error)
                break

    async def _receive_messages(self) -> None:
        """Receive and process messages from the WebSocket server."""
        while self._running and self._ws:
            try:
                message = await self._ws.recv()
                await self._handle_message(message)

            except websockets.exceptions.ConnectionClosed:
                logger.warning("WebSocket connection closed")
                break
            except Exception as error:
                logger.exception("Error receiving message: %s", error)
                break

    async def _handle_message(self, message: str) -> None:
        """
        Handle incoming WebSocket message.

        Args:
            message: Raw message string from WebSocket
        """
        try:
            logger.debug("Received WebSocket payload: %s", message)
            data = json.loads(message)
            message_type = data.get("type")

            # Log all incoming messages for debugging
            logger.debug("Received WebSocket message: type=%s, data=%s", message_type, data)
            

            if message_type == "pong":
                logger.debug("Received pong from server")

            elif message_type in ("trade_signal", "trade_created"):
                # Extract signal data
                # Support multiple account ID field names
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                # Support multiple signal data formats:
                # 1. data.signal (standard format)
                # 2. data.trade (trade_created format)
                # 3. data itself (direct format)
                signal_data = data.get("signal") or data.get("trade") or data

                # Check if account_id is in signal_data as fallback
                if not account_id:
                    account_id = signal_data.get("account_id") or signal_data.get("accountId") or signal_data.get("tradingAccountId")

                if not account_id:
                    logger.warning("Received trade signal without account_id: full_data=%s, signal_data=%s", data, signal_data)
                    return

                if account_id not in self._registered_accounts:
                    logger.warning("Received signal for unregistered account %s", account_id)
                    return

                # Parse signal
                signal = self._parse_signal(signal_data)

                if signal:
                    logger.info(
                        "Trade signal received account=%s %s",
                        account_id,
                        _summarize_signal(signal),
                    )

                    # Call the callback if provided
                    if self.on_signal_callback:
                        try:
                            result = self.on_signal_callback(account_id, signal)
                            # If callback is async, await it
                            if asyncio.iscoroutine(result):
                                await result
                        except Exception as callback_error:
                            logger.exception("Error in signal callback: %s", callback_error)
                else:
                    logger.warning("Failed to parse trade signal: %s", signal_data)

            elif message_type == "trade_close_full":
                # Handle full close signal
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                trade_data = data.get("trade", {})

                if not account_id:
                    logger.warning("Received close signal without account_id: %s", data)
                    return

                if account_id not in self._registered_accounts:
                    logger.warning("Received close signal for unregistered account %s", account_id)
                    return

                # Extract order ticket
                order_ticket = data.get("ticket") or trade_data.get("order_ticket")
                if not order_ticket:
                    logger.warning("Received close signal without order_ticket: %s", data)
                    return

                logger.info(
                    "Close signal received account=%s order_ticket=%s",
                    account_id,
                    order_ticket,
                )

                # Call the close callback if provided
                if self.on_close_callback:
                    try:
                        result = self.on_close_callback(account_id, int(order_ticket))
                        # If callback is async, await it
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception as callback_error:
                        logger.exception("Error in close callback: %s", callback_error)

            elif message_type == "trade_close_half":
                # Handle half close signal
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                trade_data = data.get("trade", {})

                if not account_id:
                    logger.warning("Received half close signal without account_id: %s", data)
                    return

                if account_id not in self._registered_accounts:
                    logger.warning("Received half close signal for unregistered account %s", account_id)
                    return

                # Extract order ticket, volume, and trade_id - support both formats
                order_ticket = trade_data.get("order_ticket") or data.get("ticket")
                # Volume can be in trade_data (old format) or directly in data (new format)
                volume = trade_data.get("volume") or data.get("volume")
                # Extract trade_id from various possible locations
                trade_id = (
                    data.get("tradeId") or
                    data.get("trade_id") or
                    trade_data.get("tradeId") or
                    trade_data.get("trade_id") or
                    trade_data.get("_id") or
                    trade_data.get("id")
                )

                if not order_ticket:
                    logger.warning("Received half close signal without order_ticket: %s", data)
                    return

                if volume is None:
                    logger.warning("Received half close signal without volume: %s", data)
                    return

                logger.info(
                    "Half close signal received account=%s order_ticket=%s volume=%s trade_id=%s",
                    account_id,
                    order_ticket,
                    volume,
                    trade_id,
                )

                # Call the half close callback if provided
                if self.on_half_close_callback:
                    try:
                        result = self.on_half_close_callback(account_id, int(order_ticket), float(volume), trade_id)
                        # If callback is async, await it
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception as callback_error:
                        logger.exception("Error in half close callback: %s", callback_error)

            elif message_type == "trade_auto_close":
                # Handle automatic close event
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                trade_data = data.get("trade", {})

                if not account_id:
                    logger.warning("Received auto close event without account_id: %s", data)
                    return

                if account_id not in self._registered_accounts:
                    logger.warning("Received auto close event for unregistered account %s", account_id)
                    return

                # Extract order ticket
                order_ticket = trade_data.get("order_ticket") or data.get("ticket")
                if not order_ticket:
                    logger.warning("Received auto close event without order_ticket: %s", data)
                    return

                logger.info(
                    "Auto close event received account=%s order_ticket=%s",
                    account_id,
                    order_ticket,
                )

                # Call the auto close callback if provided
                if self.on_auto_close_callback:
                    try:
                        result = self.on_auto_close_callback(account_id, int(order_ticket))
                        # If callback is async, await it
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception as callback_error:
                        logger.exception("Error in auto close callback: %s", callback_error)

            elif message_type == "trade_move_sl":
                # Handle move stop loss signal
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                trade_data = data.get("trade", {})

                if not account_id:
                    logger.warning("Received move SL signal without account_id: %s", data)
                    return

                if account_id not in self._registered_accounts:
                    logger.warning("Received move SL signal for unregistered account %s", account_id)
                    return

                # Extract ticket and stop_loss
                ticket = data.get("ticket") or trade_data.get("ticket")
                stop_loss = data.get("stopLoss") or data.get("stop_loss") or trade_data.get("stopLoss") or trade_data.get("stop_loss")

                if not ticket:
                    logger.warning("Received move SL signal without ticket: %s", data)
                    return

                if stop_loss is None:
                    logger.warning("Received move SL signal without stop_loss: %s", data)
                    return

                logger.info(
                    "Move SL signal received account=%s ticket=%s stop_loss=%s",
                    account_id,
                    ticket,
                    stop_loss,
                )

                # Call the move SL callback if provided
                if self.on_move_sl_callback:
                    try:
                        result = self.on_move_sl_callback(account_id, int(ticket), float(stop_loss))
                        # If callback is async, await it
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception as callback_error:
                        logger.exception("Error in move SL callback: %s", callback_error)

            elif message_type == "account_state_changed":
                # Handle account state change event
                account_id = (
                    data.get("account_id") or
                    data.get("accountId") or
                    data.get("tradingAccountId")
                )
                new_state = data.get("state") or data.get("newState")

                if not account_id:
                    logger.warning("Received state change event without account_id: %s", data)
                    return

                if not new_state:
                    logger.warning("Received state change event without state: %s", data)
                    return

                logger.info(
                    "Account state change received account=%s new_state=%s",
                    account_id,
                    new_state,
                )

                # Call the state change callback if provided
                if self.on_state_change_callback:
                    try:
                        result = self.on_state_change_callback(account_id, new_state)
                        # If callback is async, await it
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception as callback_error:
                        logger.exception("Error in state change callback: %s", callback_error)

            else:
                logger.debug("Received unknown message type: %s", message_type)

        except json.JSONDecodeError as error:
            logger.warning("Failed to parse WebSocket message: %s", error)
        except Exception as error:
            logger.exception("Error handling WebSocket message: %s", error)

    def _parse_signal(self, signal_data: Dict[str, Any]) -> Optional[TradeSignal]:
        """
        Parse signal data into TradeSignal object.

        Args:
            signal_data: Signal data from WebSocket message

        Returns:
            TradeSignal object if parsing successful, None otherwise
        """
        try:
            # Extract signal fields - support multiple field name formats
            pair = signal_data.get("pair") or signal_data.get("symbol")
            entry = signal_data.get("entry") or signal_data.get("entry_price")
            stop_loss = signal_data.get("stop_loss") or signal_data.get("sl")
            take_profit = signal_data.get("take_profit") or signal_data.get("tp", [])
            direction = signal_data.get("direction")

            # Ensure take_profit is a list
            if not isinstance(take_profit, list):
                take_profit = [take_profit] if take_profit is not None else []

            # Create TradeSignal
            signal = TradeSignal(
                pair=pair,
                entry=float(entry) if entry is not None else None,
                stop_loss=float(stop_loss) if stop_loss is not None else None,
                take_profit=[float(tp) if tp is not None else None for tp in take_profit],
                direction=direction,
                raw=signal_data,
            )

            return signal

        except Exception as error:
            logger.exception("Failed to parse signal data: %s", error)
            return None

    async def start(self) -> None:
        """Start the WebSocket client with automatic reconnection."""
        self._running = True

        while self._running:
            try:
                # Connect to server
                await self.connect()

                # Start ping task
                self._ping_task = asyncio.create_task(self._send_ping())

                # Start receive task
                self._receive_task = asyncio.create_task(self._receive_messages())

                # Wait for receive task to complete (connection closed)
                await self._receive_task

            except Exception as error:
                logger.exception("WebSocket client error: %s", error)

            finally:
                # Cancel ping task
                if self._ping_task and not self._ping_task.done():
                    self._ping_task.cancel()
                    try:
                        await self._ping_task
                    except asyncio.CancelledError:
                        pass

                # Close WebSocket connection
                if self._ws:
                    try:
                        await self._ws.close()
                    except Exception as close_error:
                        logger.debug("Error closing WebSocket: %s", close_error)

                self._ws = None
                self._registered_accounts.clear()

            # Reconnect after delay if still running
            if self._running:
                logger.info("Reconnecting in %.1f seconds...", self.reconnect_delay)
                await asyncio.sleep(self.reconnect_delay)

    async def stop(self) -> None:
        """Stop the WebSocket client."""
        logger.info("Stopping WebSocket client...")
        self._running = False

        # Cancel receive task
        if self._receive_task and not self._receive_task.done():
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

        # Cancel ping task
        if self._ping_task and not self._ping_task.done():
            self._ping_task.cancel()
            try:
                await self._ping_task
            except asyncio.CancelledError:
                pass

        # Close WebSocket connection
        if self._ws:
            try:
                await self._ws.close()
            except Exception as close_error:
                logger.debug("Error closing WebSocket: %s", close_error)

        logger.info("WebSocket client stopped")


__all__ = [
    "WebSocketClient",
]

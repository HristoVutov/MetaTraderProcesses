"""Main entry point for MetaTrader Processes standalone service.

This service:
- Connects to MongoDB to load trading accounts
- Connects to WebSocket server to receive trade signals
- Manages MT5 terminals for each trading account
- Executes trades based on signals
- Updates account statistics to MongoDB
"""

import asyncio
import logging
import signal
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Handle imports for both direct script execution and module execution
try:
    # Try importing as a module (when run from parent directory)
    from MetaTraderProcesses.config import ServiceConfig, load_env_file, configure_logging
    from MetaTraderProcesses.websocket_client import WebSocketClient
    from MetaTraderProcesses.signal_executor import execute_trade_signal, _extract_trade_id
    from MetaTraderProcesses.account_stats import update_account_stats, reconcile_open_trades
    from MetaTraderProcesses.account_history import publish_account_history_snapshot
    from MetaTraderProcesses.mt5_manager import get_or_create_mt5_path, close_all_mt5_terminals
    from MetaTraderProcesses.mt5.trader import MT5Trader
    from MetaTraderProcesses.models import TradeSignal
    from MetaTraderProcesses.storage.mongodb_client import MongoDBClient
    from MetaTraderProcesses.utils.error_reporting import report_error, update_account_status
except ModuleNotFoundError:
    # Fall back to relative imports (when run directly from MetaTraderProcesses directory)
    from config import ServiceConfig, load_env_file, configure_logging
    from websocket_client import WebSocketClient
    from signal_executor import execute_trade_signal, _extract_trade_id
    from account_stats import update_account_stats, reconcile_open_trades
    from account_history import publish_account_history_snapshot
    from mt5_manager import get_or_create_mt5_path, close_all_mt5_terminals
    from mt5.trader import MT5Trader
    from models import TradeSignal
    from storage.mongodb_client import MongoDBClient
    from utils.error_reporting import report_error, update_account_status

logger = logging.getLogger(__name__)


class MetaTraderService:
    """Main service class for managing MT5 trading accounts."""

    def __init__(self, config: ServiceConfig):
        """
        Initialize the MetaTrader service.

        Args:
            config: Service configuration
        """
        self.config = config
        self.mongodb_client: Optional[MongoDBClient] = None
        self.websocket_client: Optional[WebSocketClient] = None
        self.traders: Dict[str, MT5Trader] = {}
        self.account_ids: List[str] = []
        self._running = False
        self._stats_tasks: List[asyncio.Task] = []
        self._history_tasks: Dict[str, asyncio.Task] = {}
        self._discovery_task: Optional[asyncio.Task] = None

    async def initialize(self) -> None:
        """Initialize the service by loading accounts and creating traders."""
        logger.info("Initializing MetaTrader service...")

        # Close any existing MT5 terminals
        logger.info("Closing any existing MT5 terminals...")
        closed_count = close_all_mt5_terminals()
        if closed_count > 0:
            logger.info("Closed %d existing MT5 terminal(s)", closed_count)
            await asyncio.sleep(2)  # Wait for processes to fully terminate

        # Connect to MongoDB
        logger.info("Connecting to MongoDB at %s...", self.config.mongodb_server_url)
        self.mongodb_client = MongoDBClient(self.config.mongodb_server_url)

        # Load trading accounts from MongoDB
        logger.info("Loading trading accounts from MongoDB...")
        profiles = self.mongodb_client.list_profiles()

        if not profiles:
            logger.warning("No trading accounts found in MongoDB")
            return

        logger.info("Found %d trading account(s)", len(profiles))

        # Create MT5 traders for each account
        for profile in profiles:
            # Try 'id' first, fall back to '_id' (MongoDB default)
            account_id = profile.get("id") or profile.get("_id")
            if not account_id:
                logger.warning("Skipping profile without ID: %s", profile)
                continue

            # Check if account is enabled
            enabled = profile.get("enabled", True)
            if not enabled:
                logger.info("Skipping disabled account: %s", account_id)
                continue

            # Check if account state is Active
            state = profile.get("state", "Active")
            if state != "Active":
                logger.info("Skipping account with state '%s': %s", state, account_id)
                continue

            try:
                # Extract MT5 login info
                mt5_login_info = profile.get("mt5_login_info", {})
                mt5_settings = profile.get("mt5_settings", {})

                login = mt5_login_info.get("login")
                password = mt5_login_info.get("password")
                server = mt5_login_info.get("server")

                if not login or not password:
                    logger.warning("Skipping account %s: missing MT5 credentials", account_id)
                    continue

                # Get or create MT5 terminal path
                mt5_path = get_or_create_mt5_path(account_id)

                # Create MT5 trader
                trader = MT5Trader(
                    login=int(login),
                    password=password,
                    server=server,
                    path=str(mt5_path),
                    volume=float(mt5_settings.get("volume", 0.01)),
                    deviation=int(mt5_settings.get("deviation", 20)),
                    magic=int(mt5_settings.get("magic", 123456)),
                    market_threshold_points=float(mt5_settings.get("market_threshold_points", 5.0)),
                    entry_tolerance=float(mt5_settings.get("entry_tolerance", 0.5)),
                    market_entry_abs_tolerance=float(mt5_settings.get("market_entry_abs_tolerance", 2.0)),
                    better_entry_max_ratio=float(mt5_settings.get("better_entry_max_ratio", 0.5)),
                    pending_order_expiration_minutes=mt5_settings.get("pending_order_expiration_minutes", 60),
                    trailing_threshold_buffer_points=float(mt5_settings.get("trailing_threshold_buffer_points", 5.0)),
                    open_trailing_step=float(mt5_settings.get("open_trailing_step", 10.0)),
                    symbol_aliases=mt5_settings.get("symbol_aliases"),
                )

                # Connect to MT5
                logger.info("Connecting to MT5 for account %s (login: %s)...", account_id, login)
                trader.connect()

                # Store trader
                self.traders[account_id] = trader
                self.account_ids.append(account_id)

                logger.info("Initialized MT5 trader for account %s", account_id)

                # Update account status to "Running" after successful connection
                update_account_status(
                    api_base_url=self.config.api_base_url,
                    account_id=account_id,
                    status="Running",
                )

            except Exception as error:
                logger.exception("Failed to initialize trader for account %s: %s", account_id, error)

        if not self.traders:
            raise RuntimeError("No trading accounts were successfully initialized")

        logger.info("Initialized %d MT5 trader(s)", len(self.traders))

        # Perform trade reconciliation for all initialized accounts
        logger.info("Starting trade reconciliation for all accounts...")
        for account_id, trader in self.traders.items():
            try:
                await reconcile_open_trades(account_id, trader, self.mongodb_client)
            except Exception as error:
                logger.exception("Failed to reconcile trades for account %s: %s", account_id, error)

        logger.info("Completed trade reconciliation for all accounts")

    async def start(self) -> None:
        """Start the service."""
        logger.info("Starting MetaTrader service...")
        self._running = True

        # Initialize WebSocket client
        logger.info("Initializing WebSocket client...")
        self.websocket_client = WebSocketClient(
            server_url=self.config.websocket_server_url,
            account_ids=self.account_ids,
            on_signal_callback=self._handle_signal,
            on_close_callback=self._handle_close_signal,
            on_half_close_callback=self._handle_half_close_signal,
            on_auto_close_callback=self._handle_auto_close_signal,
            on_move_sl_callback=self._handle_move_sl_signal,
            on_state_change_callback=self._handle_state_change,
            reconnect_delay=self.config.reconnect_delay,
            ping_interval=self.config.ping_interval,
            api_token=self.config.api_token,
        )

        # Start stats update tasks for each account
        logger.info("Starting account stats update tasks...")
        for account_id in self.account_ids:
            task = asyncio.create_task(self._stats_update_loop(account_id))
            self._stats_tasks.append(task)

        logger.info("Started %d stats update task(s)", len(self._stats_tasks))

        if self.config.history_snapshot_enabled:
            logger.info("Starting MT5 history snapshot tasks...")
            for account_id in self.account_ids:
                self._start_history_snapshot_task(account_id)
            logger.info("Started %d history snapshot task(s)", len(self._history_tasks))
        else:
            logger.info("MT5 history snapshot publishing is disabled")

        # Start account discovery loop to detect newly-Active accounts
        logger.info("Starting account discovery loop...")
        self._discovery_task = asyncio.create_task(self._account_discovery_loop())

        # Start WebSocket client (this will run until stopped)
        logger.info("Starting WebSocket client...")
        await self.websocket_client.start()

    async def stop(self) -> None:
        """Stop the service."""
        logger.info("Stopping MetaTrader service...")
        self._running = False

        # Update all account statuses to "Stopped"
        for account_id in self.account_ids:
            try:
                update_account_status(
                    api_base_url=self.config.api_base_url,
                    account_id=account_id,
                    status="Stopped",
                )
            except Exception as error:
                logger.warning("Failed to update status to Stopped for account %s: %s", account_id, error)

        # Stop WebSocket client
        if self.websocket_client:
            await self.websocket_client.stop()

        # Cancel stats update tasks
        for task in self._stats_tasks:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        self._stats_tasks.clear()

        # Cancel history snapshot tasks
        for account_id, task in list(self._history_tasks.items()):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            self._history_tasks.pop(account_id, None)

        # Cancel discovery task
        if self._discovery_task and not self._discovery_task.done():
            self._discovery_task.cancel()
            try:
                await self._discovery_task
            except asyncio.CancelledError:
                pass

        logger.info("MetaTrader service stopped")

    async def _handle_signal(self, account_id: str, signal: TradeSignal) -> None:
        """
        Handle incoming trade signal from WebSocket.

        Args:
            account_id: Account ID
            signal: Trade signal to execute
        """
        trader = self.traders.get(account_id)
        if not trader:
            logger.warning("Received signal for unknown account %s", account_id)
            return

        logger.info("Executing trade signal for account %s: %s", account_id, signal)

        try:
            result = await execute_trade_signal(
                account_id=account_id,
                trader=trader,
                signal=signal,
                mongodb_client=self.mongodb_client,
            )

            if result.get("success"):
                logger.info("Trade signal executed successfully account=%s", account_id)
            else:
                error_message = result.get("error", "Unknown error")
                logger.error(
                    "Trade signal execution failed account=%s error=%s",
                    account_id,
                    error_message,
                )

                # Extract trade ID from signal if available
                trade_id = None
                if hasattr(signal, 'raw') and signal.raw:
                    trade_id = _extract_trade_id(signal.raw)

                # Report error to API
                report_error(
                    api_base_url=self.config.api_base_url,
                    trading_account_id=account_id,
                    message=error_message,
                    code="TRADE_EXECUTION_FAILED",
                    trade_id=trade_id,
                )

        except Exception as error:
            error_message = str(error)
            logger.exception("Failed to execute trade signal for account %s: %s", account_id, error_message)

            # Extract trade ID from signal if available
            trade_id = None
            if hasattr(signal, 'raw') and signal.raw:
                trade_id = _extract_trade_id(signal.raw)

            # Report error to API
            report_error(
                api_base_url=self.config.api_base_url,
                trading_account_id=account_id,
                message=error_message,
                code="TRADE_EXECUTION_EXCEPTION",
                trade_id=trade_id,
            )

    async def _handle_close_signal(self, account_id: str, order_ticket: int) -> None:
        """
        Handle incoming close signal from WebSocket.

        Args:
            account_id: Account ID
            order_ticket: Order ticket to close
        """
        trader = self.traders.get(account_id)
        if not trader:
            logger.warning("Received close signal for unknown account %s", account_id)
            return

        logger.info("Closing position for account %s, ticket %s", account_id, order_ticket)

        try:
            # Close the position using the trader's close_position method
            position, result, profit = trader.close_position(order_ticket)
            logger.info(
                "Position closed successfully account=%s ticket=%s profit=%.2f",
                account_id,
                order_ticket,
                profit,
            )

            # Get profit from deal history after logging deals
            actual_profit = profit

            # Log deals related to this closing trade (same position_id)
            from datetime import datetime, timedelta, timezone
            time_from = datetime.now(timezone.utc) - timedelta(days=1)
            time_to = datetime.now(timezone.utc) + timedelta(hours=6)  # UTC+6
            deals = await asyncio.get_event_loop().run_in_executor(None, trader.history_deals, time_from, time_to)
            close_deals = []
            for deal in deals:
                if getattr(deal, "position_id", 0) == order_ticket:
                    # Collect close deals
                    if getattr(deal, "entry", 0) != 0:  # Log entries that are not 0
                        deal_time = getattr(deal, "time", 0)
                        readable_time = datetime.fromtimestamp(deal_time, timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if deal_time else 'N/A'
                        logger.info("Account %s: Deal for position %s: ticket=%s entry=%s profit=%.2f commission=%.2f swap=%.2f price=%.5f volume=%.2f time=%s symbol=%s",
                                    account_id,
                                    order_ticket,
                                    getattr(deal, "ticket", 0),
                                    getattr(deal, "entry", 0),
                                    getattr(deal, "profit", 0.0),
                                    getattr(deal, "commission", 0.0),
                                    getattr(deal, "swap", 0.0),
                                    getattr(deal, "price", 0.0),
                                    getattr(deal, "volume", 0.0),
                                    readable_time,
                                    getattr(deal, "symbol", ""))
                        close_deals.append(deal)

            # Try to get trade details from MongoDB for additional filtering
            trade_details = None
            try:
                open_trades = await asyncio.get_event_loop().run_in_executor(None, self.mongodb_client.get_open_trades, account_id)
                for trade in open_trades:
                    if trade.get("ticket") == order_ticket:
                        trade_details = trade
                        logger.info(f"Found trade details in MongoDB for ticket {order_ticket}: deal={trade.get('deal')}, order={trade.get('order')}, requestId={trade.get('requestId')}")
                        break
            except Exception as trade_e:
                logger.warning(f"Could not fetch trade details from MongoDB for ticket {order_ticket}: {trade_e}")

            # Get the most recent close deal
            if close_deals:
                close_deals.sort(key=lambda d: getattr(d, "time", 0), reverse=True)
                latest_close_deal = close_deals[0]
                actual_profit = getattr(latest_close_deal, "profit", 0.0)
                logger.info("Extracted profit from latest close deal: %.2f", actual_profit)
            else:
                logger.warning("No close deals found for position %s", order_ticket)

            # Use result data directly
            commission = getattr(result, "commission", 0.0) if result else 0.0
            swap = getattr(result, "swap", 0.0) if result else 0.0
            close_price = getattr(result, "price", 0.0) if result else 0.0
            closing_volume = getattr(position, "volume", 0.0) if position else 0.0

            # Notify backend about the trade close
            await asyncio.get_event_loop().run_in_executor(
                None,
                self.mongodb_client.close_trade,
                order_ticket,
                actual_profit,
                commission,
                swap,
                close_price,
                closing_volume,
                account_id,
            )
            logger.info(
                "Notified backend of trade close account=%s ticket=%s profit=%.2f commission=%.2f swap=%.2f close_price=%.5f closing_volume=%.2f",
                account_id,
                order_ticket,
                actual_profit,
                commission,
                swap,
                close_price,
                closing_volume,
            )

        except Exception as error:
            logger.exception("Failed to close position for account %s, ticket %s: %s", account_id, order_ticket, error)

    async def _handle_half_close_signal(self, account_id: str, order_ticket: int, volume: float, trade_id: Optional[str] = None) -> None:
        """
        Handle incoming half close signal from WebSocket.

        Args:
            account_id: Account ID
            order_ticket: Order ticket to partially close
            volume: Volume to close
        """
        trader = self.traders.get(account_id)
        if not trader:
            logger.warning("Received half close signal for unknown account %s", account_id)
            return

        logger.info("Partially closing position for account %s, ticket %s, volume %s", account_id, order_ticket, volume)

        try:
            # Partially close the position using the trader's close_position_partial method
            position, result, _ = trader.close_position_partial(order_ticket, volume)
            logger.info(
                "Position partially closed successfully account=%s ticket=%s volume=%s",
                account_id,
                order_ticket,
                volume,
            )

            # Get profit from deal history after logging deals
            actual_profit = 0.0

            # Log deals related to this closing trade (same position_id)
            from datetime import datetime, timedelta, timezone
            time_from = datetime.now(timezone.utc) - timedelta(days=1)
            time_to = datetime.now(timezone.utc) + timedelta(hours=6)  # UTC+6
            deals = await asyncio.get_event_loop().run_in_executor(None, trader.history_deals, time_from, time_to)
            close_deals = []
            for deal in deals:
                if getattr(deal, "position_id", 0) == order_ticket:
                    # Collect close deals
                    if getattr(deal, "entry", 0) != 0:  # Log entries that are not 0
                        deal_time = getattr(deal, "time", 0)
                        readable_time = datetime.fromtimestamp(deal_time, timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') if deal_time else 'N/A'
                        logger.info("Account %s: Deal for position %s: ticket=%s entry=%s profit=%.2f commission=%.2f swap=%.2f price=%.5f volume=%.2f time=%s symbol=%s",
                                    account_id,
                                    order_ticket,
                                    getattr(deal, "ticket", 0),
                                    getattr(deal, "entry", 0),
                                    getattr(deal, "profit", 0.0),
                                    getattr(deal, "commission", 0.0),
                                    getattr(deal, "swap", 0.0),
                                    getattr(deal, "price", 0.0),
                                    getattr(deal, "volume", 0.0),
                                    readable_time,
                                    getattr(deal, "symbol", ""))
                        close_deals.append(deal)

            # Try to get trade details from MongoDB for additional filtering
            trade_details = None
            try:
                open_trades = await asyncio.get_event_loop().run_in_executor(None, self.mongodb_client.get_open_trades, account_id)
                for trade in open_trades:
                    if trade.get("ticket") == order_ticket:
                        trade_details = trade
                        logger.info(f"Found trade details in MongoDB for partial close ticket {order_ticket}: deal={trade.get('deal')}, order={trade.get('order')}, requestId={trade.get('requestId')}")
                        break
            except Exception as trade_e:
                logger.warning(f"Could not fetch trade details from MongoDB for partial close ticket {order_ticket}: {trade_e}")

            # Get the most recent close deal
            if close_deals:
                close_deals.sort(key=lambda d: getattr(d, "time", 0), reverse=True)
                latest_close_deal = close_deals[0]
                actual_profit = getattr(latest_close_deal, "profit", 0.0)
                logger.info("Extracted profit from latest close deal for partial close: %.2f", actual_profit)
            else:
                logger.warning("No close deals found for position %s", order_ticket)

            # Use result data directly
            commission = getattr(result, "commission", 0.0) if result else 0.0
            swap = getattr(result, "swap", 0.0) if result else 0.0
            close_price = getattr(result, "price", 0.0) if result else 0.0
            closing_volume = volume  # For partial close, this is the volume parameter

            # Notify backend about the partial trade close
            await asyncio.get_event_loop().run_in_executor(
                None,
                self.mongodb_client.close_trade,
                order_ticket,
                actual_profit,
                commission,
                swap,
                close_price,
                closing_volume,
                account_id,
            )
            logger.info(
                "Notified backend of partial trade close account=%s ticket=%s profit=%.2f commission=%.2f swap=%.2f close_price=%.5f closing_volume=%.2f",
                account_id,
                order_ticket,
                actual_profit,
                commission,
                swap,
                close_price,
                closing_volume,
            )

        except Exception as error:
            logger.exception("Failed to partially close position for account %s, ticket %s, volume %s: %s", account_id, order_ticket, volume, error)

    async def _handle_auto_close_signal(self, account_id: str, order_ticket: int) -> None:
        """
        Handle incoming automatic close event from WebSocket.

        Args:
            account_id: Account ID
            order_ticket: Order ticket that was automatically closed
        """
        logger.info("Auto close event processed for account %s, ticket %s", account_id, order_ticket)

        # The actual position close detection and MongoDB update is handled
        # in the stats update loop, so we just log the event here
        # This callback is mainly for any additional processing if needed

    async def _handle_move_sl_signal(self, account_id: str, ticket: int, stop_loss: float) -> None:
        """
        Handle incoming move stop loss signal from WebSocket.

        Args:
            account_id: Account ID
            ticket: Order ticket to modify
            stop_loss: New stop loss value
        """
        trader = self.traders.get(account_id)
        if not trader:
            logger.warning("Received move SL signal for unknown account %s", account_id)
            return

        logger.info("Moving stop loss for account %s, ticket %s to %.5f", account_id, ticket, stop_loss)

        try:
            # Update stop loss using the trader's update_stop_loss method
            position, result, new_sl = trader.update_stop_loss(ticket, stop_loss)
            logger.info(
                "Stop loss updated successfully account=%s ticket=%s new_sl=%.5f",
                account_id,
                ticket,
                new_sl,
            )

            # Update the trade record in MongoDB
            # First, get the trade_id from open trades
            open_trades = await asyncio.get_event_loop().run_in_executor(None, self.mongodb_client.get_open_trades, account_id)
            trade_id = None
            if open_trades:
                for trade in open_trades:
                    if trade.get("ticket") == ticket:
                        trade_id = trade.get("id") or trade.get("_id")
                        break

            if trade_id:
                # Update the stop_loss in MongoDB (assuming there's an update endpoint)
                # For now, we'll log it as the specific endpoint might need to be added
                logger.info("Trade %s stop loss updated to %.5f in MT5, MongoDB update may be needed", trade_id, new_sl)
                # TODO: Add MongoDB update if endpoint exists
            else:
                logger.warning("Could not find trade_id for ticket %s to update MongoDB", ticket)

        except Exception as error:
            logger.exception("Failed to move stop loss for account %s, ticket %s: %s", account_id, ticket, error)

            # Report error to API
            report_error(
                api_base_url=self.config.api_base_url,
                trading_account_id=account_id,
                message=str(error),
                code="STOP_LOSS_UPDATE_FAILED",
                trade_id=str(ticket),
            )

    async def _handle_state_change(self, account_id: str, new_state: str) -> None:
        """
        Handle account state change event from WebSocket.

        Args:
            account_id: Account ID
            new_state: New state value (Active or Inactive)
        """
        logger.info("Processing state change for account %s: new_state=%s", account_id, new_state)

        if new_state == "Inactive":
            # Stop the terminal for this account
            trader = self.traders.get(account_id)
            if trader:
                try:
                    logger.info("Stopping MT5 terminal for account %s due to state change to Inactive", account_id)

                    # Try to terminate the MT5 terminal process
                    try:
                        import psutil
                        from pathlib import Path

                        # Get the terminal path from the trader
                        terminal_path = Path(trader.path).resolve() if trader.path else None

                        if terminal_path:
                            # Find and terminate the process running from this path
                            for proc in psutil.process_iter(['name', 'exe', 'pid']):
                                try:
                                    proc_name = proc.info.get('name', '').lower()
                                    if proc_name in ('terminal64.exe', 'terminal.exe'):
                                        proc_exe = proc.info.get('exe')
                                        if proc_exe:
                                            proc_exe_path = Path(proc_exe).resolve()
                                            # Check if this process is from the same folder as our terminal
                                            if proc_exe_path.parent == terminal_path.parent:
                                                logger.info("Terminating MT5 process PID %s for account %s", proc.pid, account_id)
                                                proc.terminate()
                                                try:
                                                    proc.wait(timeout=5)
                                                    logger.info("MT5 process terminated successfully")
                                                except psutil.TimeoutExpired:
                                                    logger.warning("Force killing MT5 process PID %s", proc.pid)
                                                    proc.kill()
                                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                                    continue
                    except ImportError:
                        logger.warning("psutil not available - cannot terminate MT5 process")
                    except Exception as proc_error:
                        logger.warning("Error terminating MT5 process for account %s: %s", account_id, proc_error)

                    # Remove from traders dict (this stops new trades from being executed)
                    del self.traders[account_id]

                    await self._stop_history_snapshot_task(account_id)

                    # Remove from account_ids list (this stops WebSocket subscriptions)
                    if account_id in self.account_ids:
                        self.account_ids.remove(account_id)

                    # Update account status to "Stopped"
                    update_account_status(
                        api_base_url=self.config.api_base_url,
                        account_id=account_id,
                        status="Stopped",
                    )

                    logger.info("Successfully stopped trading for account %s", account_id)

                except Exception as error:
                    logger.exception("Failed to stop trading for account %s: %s", account_id, error)
            else:
                logger.warning("No trader found for account %s when processing state change", account_id)

        elif new_state == "Active":
            # Start the terminal for this account if not already running
            if account_id in self.traders:
                logger.info("Account %s is already running, ignoring state change to Active", account_id)
                return

            try:
                logger.info("Starting MT5 terminal for account %s due to state change to Active", account_id)

                # Fetch account profile from MongoDB
                profile = await asyncio.get_event_loop().run_in_executor(
                    None, self.mongodb_client.get_profile, account_id
                )

                if not profile:
                    logger.warning("Could not fetch profile for account %s", account_id)
                    return

                # Check if account is enabled
                enabled = profile.get("enabled", True)
                if not enabled:
                    logger.info("Account %s is disabled, not starting", account_id)
                    return

                # Extract MT5 login info
                mt5_login_info = profile.get("mt5_login_info", {})
                mt5_settings = profile.get("mt5_settings", {})

                login = mt5_login_info.get("login")
                password = mt5_login_info.get("password")
                server = mt5_login_info.get("server")

                if not login or not password:
                    logger.warning("Account %s missing MT5 credentials, not starting", account_id)
                    return

                # Get or create MT5 terminal path
                mt5_path = get_or_create_mt5_path(account_id)

                # Create MT5 trader
                trader = MT5Trader(
                    login=int(login),
                    password=password,
                    server=server,
                    path=str(mt5_path),
                    volume=float(mt5_settings.get("volume", 0.01)),
                    deviation=int(mt5_settings.get("deviation", 20)),
                    magic=int(mt5_settings.get("magic", 123456)),
                    market_threshold_points=float(mt5_settings.get("market_threshold_points", 5.0)),
                    entry_tolerance=float(mt5_settings.get("entry_tolerance", 0.5)),
                    market_entry_abs_tolerance=float(mt5_settings.get("market_entry_abs_tolerance", 2.0)),
                    better_entry_max_ratio=float(mt5_settings.get("better_entry_max_ratio", 0.5)),
                    pending_order_expiration_minutes=mt5_settings.get("pending_order_expiration_minutes", 60),
                    trailing_threshold_buffer_points=float(mt5_settings.get("trailing_threshold_buffer_points", 5.0)),
                    open_trailing_step=float(mt5_settings.get("open_trailing_step", 10.0)),
                    symbol_aliases=mt5_settings.get("symbol_aliases"),
                )

                # Connect to MT5
                logger.info("Connecting to MT5 for account %s (login: %s)...", account_id, login)
                await asyncio.get_event_loop().run_in_executor(None, trader.connect)

                # Store trader
                self.traders[account_id] = trader
                if account_id not in self.account_ids:
                    self.account_ids.append(account_id)

                logger.info("Initialized MT5 trader for account %s", account_id)

                # Update account status to "Running"
                update_account_status(
                    api_base_url=self.config.api_base_url,
                    account_id=account_id,
                    status="Running",
                )

                # Start stats update task for this account
                task = asyncio.create_task(self._stats_update_loop(account_id))
                self._stats_tasks.append(task)

                self._start_history_snapshot_task(account_id)

                logger.info("Successfully started trading for account %s", account_id)

            except Exception as error:
                logger.exception("Failed to start trading for account %s: %s", account_id, error)

    async def _account_discovery_loop(self) -> None:
        """
        Periodic task to discover newly-Active accounts and start them.

        This loop checks all accounts in the database and starts any that are
        Active and enabled but not currently running.
        """
        logger.info("Started account discovery loop")

        while self._running:
            try:
                # Wait before checking (to avoid checking immediately at startup)
                await asyncio.sleep(self.config.stats_update_interval)

                if not self._running:
                    break

                # Fetch all profiles from MongoDB
                profiles = await asyncio.get_event_loop().run_in_executor(
                    None, self.mongodb_client.list_profiles
                )

                if not profiles:
                    continue

                # Check each profile for newly-Active accounts
                for profile in profiles:
                    account_id = profile.get("id") or profile.get("_id")
                    if not account_id:
                        continue

                    # Skip if already running
                    if account_id in self.traders:
                        continue

                    # Check if account is Active and enabled
                    state = profile.get("state", "Active")
                    enabled = profile.get("enabled", True)

                    if state == "Active" and enabled:
                        logger.info("Discovered newly-Active account %s, starting terminal...", account_id)
                        await self._handle_state_change(account_id, "Active")

            except Exception as error:
                logger.exception("Error in account discovery loop: %s", error)

        logger.info("Stopped account discovery loop")

    def _start_history_snapshot_task(self, account_id: str) -> None:
        if not self.config.history_snapshot_enabled:
            return
        if account_id in self._history_tasks and not self._history_tasks[account_id].done():
            return
        task = asyncio.create_task(self._history_snapshot_loop(account_id))
        self._history_tasks[account_id] = task

    async def _stop_history_snapshot_task(self, account_id: str) -> None:
        task = self._history_tasks.pop(account_id, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _history_snapshot_loop(self, account_id: str) -> None:
        """Periodically publish MT5 account history snapshots for AI agents."""
        logger.info("Started history snapshot loop for account %s", account_id)

        while self._running and account_id in self.traders:
            try:
                trader = self.traders.get(account_id)
                if not trader:
                    break

                await publish_account_history_snapshot(
                    account_id=account_id,
                    trader=trader,
                    mongodb_client=self.mongodb_client,
                    days=self.config.history_snapshot_days,
                    max_items=self.config.history_snapshot_max_items,
                )
            except Exception as error:
                logger.exception("Error publishing history snapshot for account %s: %s", account_id, error)

            await asyncio.sleep(self.config.history_snapshot_interval)

        logger.info("Stopped history snapshot loop for account %s", account_id)

    async def _stats_update_loop(self, account_id: str) -> None:
        """
        Periodic task to update account statistics.

        Args:
            account_id: Account ID
        """
        trader = self.traders.get(account_id)
        if not trader:
            logger.warning("Stats update loop: trader not found for account %s", account_id)
            return

        logger.info("Started stats update loop for account %s", account_id)

        while self._running:
            try:
                # Update account stats - returns (stats, state) tuple
                stats, account_state = await update_account_stats(
                    account_id=account_id,
                    trader=trader,
                    mongodb_client=self.mongodb_client,
                )

                # Check if account state changed to Inactive
                if account_state == "Inactive":
                    logger.info("Account %s state is Inactive - stopping terminal from stats loop", account_id)
                    await self._handle_state_change(account_id, "Inactive")
                    break  # Exit the stats loop since terminal is being stopped

                if stats:
                    logger.debug("Updated stats for account %s: balance=%.2f, equity=%.2f",
                               account_id, stats.get("balance", 0), stats.get("equity", 0))

            except Exception as error:
                logger.exception("Error updating stats for account %s: %s", account_id, error)

            # Wait for next update
            await asyncio.sleep(self.config.stats_update_interval)

        logger.info("Stopped stats update loop for account %s", account_id)


async def main() -> None:
    """Main entry point."""
    # Load environment variables
    load_env_file()

    # Configure logging
    configure_logging()

    # Load configuration
    config = ServiceConfig.from_env()

    # Create service
    service = MetaTraderService(config)

    # Setup signal handlers for graceful shutdown
    stop_event = asyncio.Event()

    def signal_handler(sig, frame):
        logger.info("Received signal %s, shutting down...", sig)
        stop_event.set()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        # Initialize service
        await service.initialize()

        # Start service in background
        service_task = asyncio.create_task(service.start())

        # Wait for stop signal
        await stop_event.wait()

        # Stop service
        await service.stop()

        # Wait for service task to complete
        try:
            await asyncio.wait_for(service_task, timeout=10.0)
        except asyncio.TimeoutError:
            logger.warning("Service task did not complete within timeout")
            service_task.cancel()

    except Exception as error:
        logger.exception("Fatal error: %s", error)
        # Update all account statuses to "Stopped" on crash
        if service and service.account_ids:
            for account_id in service.account_ids:
                try:
                    update_account_status(
                        api_base_url=service.config.api_base_url,
                        account_id=account_id,
                        status="Stopped",
                    )
                except Exception as status_error:
                    logger.warning("Failed to update status to Stopped for account %s: %s", account_id, status_error)
        sys.exit(1)

    logger.info("Service shutdown complete")


if __name__ == "__main__":
    asyncio.run(main())

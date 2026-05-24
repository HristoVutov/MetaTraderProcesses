#!/usr/bin/env python3
"""Test script for trade close detection functionality."""

import asyncio
import logging
import sys
from pathlib import Path

# Add the current directory to Python path for imports
sys.path.insert(0, str(Path(__file__).parent))

try:
    from mt5.trader import MT5Trader
    from config import ServiceConfig, load_env_file
except ImportError as e:
    print(f"Import error: {e}")
    print("Make sure you're running this from the MetaTraderProcesses directory")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)

async def test_trade_close_detection():
    """Test the trade close detection functionality."""
    try:
        # Load environment
        load_env_file()
        config = ServiceConfig.from_env()

        # Create trader instance (using first account from config)
        # You'll need to modify this based on your actual account setup
        trader_config = {
            "login": 125627322,  # Example login - replace with actual
            "password": "your_password",  # Replace with actual password
            "server": "TradeQuo-Server",  # Replace with actual server
            "path": config.mt5_terminal_base_name,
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
        }

        trader = MT5Trader(**trader_config)

        # Connect to MT5
        logger.info("Connecting to MT5...")
        trader.connect()

        # Test position detection
        logger.info("Testing position detection...")
        positions = trader.list_open_positions()
        logger.info(f"Found {len(positions)} open positions")

        for pos in positions:
            ticket = getattr(pos, 'ticket', 0)
            symbol = getattr(pos, 'symbol', 'N/A')
            volume = getattr(pos, 'volume', 0.0)
            profit = getattr(pos, 'profit', 0.0)
            logger.info(f"Position: ticket={ticket}, symbol={symbol}, volume={volume}, profit={profit}")

        # Test closed position data retrieval (if you have a known closed ticket)
        # Replace 123456 with an actual closed position ticket from your account
        test_ticket = 123456  # Replace with actual ticket number
        logger.info(f"Testing closed position data retrieval for ticket {test_ticket}...")

        close_data = trader.get_closed_position_profit(test_ticket)
        if close_data:
            logger.info(f"Close data found: {close_data}")
        else:
            logger.info("No close data found for ticket (expected if ticket doesn't exist or position still open)")

        # Test position tracking
        logger.info("Testing position tracking...")
        closed_positions = trader.detect_closed_positions()
        logger.info(f"Detected {len(closed_positions)} closed positions: {closed_positions}")

        logger.info("Test completed successfully!")

    except Exception as e:
        logger.exception(f"Test failed: {e}")
        return False

    return True

if __name__ == "__main__":
    logger.info("Starting trade close detection test...")

    success = asyncio.run(test_trade_close_detection())

    if success:
        logger.info("✅ All tests passed!")
        sys.exit(0)
    else:
        logger.error("❌ Tests failed!")
        sys.exit(1)
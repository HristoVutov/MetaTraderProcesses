"""Configuration management for MetaTrader Processes service.

This module handles:
- Loading configuration from environment variables
- Providing configuration to other modules
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def normalize_backend_root_url(url: str) -> str:
    """Return the backend root URL, accepting either root or /api input."""
    normalized = (url or "").rstrip("/")
    if normalized.endswith("/api"):
        normalized = normalized[:-4]
    return normalized


@dataclass
class ServiceConfig:
    """Configuration for the MetaTrader Processes service."""

    # MongoDB Configuration
    mongodb_server_url: str

    # WebSocket Configuration
    websocket_server_url: str

    # API Configuration
    api_base_url: str
    api_token: Optional[str] = None

    # MT5 Terminal Configuration
    mt5_base_path: Path
    mt5_terminal_base_name: str

    # Service Configuration
    stats_update_interval: float = 60.0  # seconds
    reconnect_delay: float = 5.0  # seconds
    ping_interval: float = 30.0  # seconds
    history_snapshot_enabled: bool = True
    history_snapshot_interval: float = 3600.0  # seconds
    history_snapshot_days: int = 90
    history_snapshot_max_items: int = 2000

    @classmethod
    def from_env(cls) -> "ServiceConfig":
        """
        Load configuration from environment variables.

        Returns:
            ServiceConfig instance

        Raises:
            ValueError: If required environment variables are missing
        """
        # MongoDB Configuration
        mongodb_server_url = os.getenv("MONGODB_SERVER_URL")
        if not mongodb_server_url:
            raise ValueError("MONGODB_SERVER_URL environment variable is required")
        mongodb_server_url = normalize_backend_root_url(mongodb_server_url)

        # WebSocket Configuration
        websocket_server_url = os.getenv("WS_SERVER_URL", "ws://localhost:3000")

        # API Configuration
        api_base_url = normalize_backend_root_url(os.getenv("API_BASE_URL", mongodb_server_url))
        api_token = os.getenv("API_BEARER_TOKEN") or os.getenv("AGENT_API_TOKEN")

        # MT5 Terminal Configuration
        mt5_base_path_str = os.getenv("MT5_BASE_PATH")
        if not mt5_base_path_str:
            # Default to Documents/TraderPal/MT5 TerminalBase
            documents_folder = Path.home() / "Documents" / "TraderPal"
            mt5_base_path = documents_folder / "MT5 TerminalBase"
        else:
            mt5_base_path = Path(mt5_base_path_str)

        mt5_terminal_base_name = os.getenv("MT5_TERMINAL_BASE_NAME")
        if not mt5_terminal_base_name:
            # Default to Documents/TraderPal/MT5 Terminal
            documents_folder = Path.home() / "Documents" / "TraderPal"
            mt5_terminal_base_name = str(documents_folder / "MT5 Terminal")

        # Service Configuration
        stats_update_interval = float(os.getenv("STATS_UPDATE_INTERVAL", "60.0"))
        reconnect_delay = float(os.getenv("WS_RECONNECT_DELAY", "5.0"))
        ping_interval = float(os.getenv("WS_PING_INTERVAL", "30.0"))
        history_snapshot_enabled = os.getenv("MT5_HISTORY_SNAPSHOT_ENABLED", "true").strip().lower() not in {
            "0",
            "false",
            "no",
            "off",
        }
        history_snapshot_interval = float(os.getenv("MT5_HISTORY_SNAPSHOT_INTERVAL", "3600.0"))
        history_snapshot_days = int(os.getenv("MT5_HISTORY_DAYS", "90"))
        history_snapshot_max_items = int(os.getenv("MT5_HISTORY_MAX_ITEMS", "2000"))

        logger.info(
            "Configuration loaded mongo=%s websocket=%s api=%s mt5_base=%s mt5_terminal=%s "
            "stats_interval=%.1fs reconnect_delay=%.1fs ping_interval=%.1fs "
            "history_enabled=%s history_interval=%.1fs history_days=%d history_max_items=%d",
            mongodb_server_url,
            websocket_server_url,
            api_base_url,
            mt5_base_path,
            mt5_terminal_base_name,
            stats_update_interval,
            reconnect_delay,
            ping_interval,
            history_snapshot_enabled,
            history_snapshot_interval,
            history_snapshot_days,
            history_snapshot_max_items,
        )

        return cls(
            mongodb_server_url=mongodb_server_url,
            websocket_server_url=websocket_server_url,
            api_base_url=api_base_url,
            api_token=api_token,
            mt5_base_path=mt5_base_path,
            mt5_terminal_base_name=mt5_terminal_base_name,
            stats_update_interval=stats_update_interval,
            reconnect_delay=reconnect_delay,
            ping_interval=ping_interval,
            history_snapshot_enabled=history_snapshot_enabled,
            history_snapshot_interval=history_snapshot_interval,
            history_snapshot_days=history_snapshot_days,
            history_snapshot_max_items=history_snapshot_max_items,
        )


def load_env_file(env_file: Optional[Path] = None) -> None:
    """
    Load environment variables from .env file.

    Args:
        env_file: Path to .env file (optional, defaults to .env relative to entry point)
    """
    if env_file is None:
        import sys
        if getattr(sys, 'frozen', False):
            # If running as a pyinstaller executable, look next to the executable
            env_file = Path(sys.executable).parent / ".env"
        else:
            # If running as a script, look in the current working directory
            env_file = Path(".env")

    if not env_file.exists():
        logger.warning(".env file not found at %s", env_file)
        return

    try:
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()

                # Skip empty lines and comments
                if not line or line.startswith("#"):
                    continue

                # Parse key=value
                if "=" in line:
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip()

                    # Remove quotes if present
                    if value.startswith('"') and value.endswith('"'):
                        value = value[1:-1]
                    elif value.startswith("'") and value.endswith("'"):
                        value = value[1:-1]

                    # Set environment variable if not already set
                    if key and key not in os.environ:
                        os.environ[key] = value

        logger.info("Loaded environment variables from %s", env_file)

    except Exception as error:
        logger.exception("Failed to load .env file: %s", error)


def configure_logging(log_level: Optional[str] = None) -> None:
    """
    Configure logging for the service.

    Args:
        log_level: Log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
    """
    if log_level is None:
        log_level = os.getenv("SCALPING_LOG_LEVEL", "INFO")

    # Convert to uppercase
    log_level = log_level.upper()

    # Configure logging
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s | %(levelname).1s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger.info("Logging configured level=%s", log_level)


__all__ = [
    "ServiceConfig",
    "load_env_file",
    "configure_logging",
    "normalize_backend_root_url",
]

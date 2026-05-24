"""MT5 Terminal Path Manager - Manages local MT5 terminal paths for trading accounts.

This module handles:
- Auto-creation of MT5 terminal folders by copying from base template
- Terminal assignment per trading account
- Detection and management of running MT5 processes
- Cleanup of unused terminals
"""

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Dict, Optional, Set

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    logging.warning("psutil not available - cannot detect running MT5 processes. Install with: pip install psutil")

logger = logging.getLogger(__name__)

# Get user's Documents folder
_DOCUMENTS_FOLDER = Path.home() / "Documents" / "TraderPal"

# Base MT5 terminal folder to copy from (read from environment)
MT5_BASE_PATH = Path(os.getenv("MT5_BASE_PATH", str(_DOCUMENTS_FOLDER / "MT5 TerminalBase")))

# Base name for MT5 terminals (will be appended with counter: Terminal1, Terminal2, etc.)
MT5_TERMINAL_BASE_NAME = os.getenv("MT5_TERMINAL_BASE_NAME", str(_DOCUMENTS_FOLDER / "MT5 Terminal"))

# Path to the mapping file that persists account-to-terminal assignments
_MAPPING_FILE = _DOCUMENTS_FOLDER / "mt5_terminal_mappings.json"

# Track assigned paths per account ID (loaded from file on first use)
_account_paths: Dict[str, Path] = {}
_mappings_loaded = False


def list_all_terminals() -> Dict[int, Path]:
    """
    List all MT5 terminal folders that exist.

    Returns:
        Dictionary mapping terminal number to path
    """
    terminals = {}

    # Get the directory where terminals are located
    base_dir = Path(MT5_TERMINAL_BASE_NAME).parent
    if not base_dir.exists():
        return terminals

    # Get the base name (e.g., "Trade Quo MT5 Terminal")
    base_name = Path(MT5_TERMINAL_BASE_NAME).name

    # Find all folders matching the pattern: {base_name}{number}
    for item in base_dir.iterdir():
        if item.is_dir() and item.name.startswith(base_name):
            # Extract the number from the end of the folder name
            suffix = item.name[len(base_name):]
            if suffix.isdigit():
                terminal_num = int(suffix)
                terminals[terminal_num] = item

    return terminals


def _is_terminal_in_use(terminal_folder: Path) -> bool:
    """
    Check if an MT5 terminal folder is currently in use by a running process.

    Args:
        terminal_folder: Path to the MT5 terminal folder

    Returns:
        True if a terminal process is running from this folder, False otherwise
    """
    if not PSUTIL_AVAILABLE:
        # If psutil is not available, assume terminal is in use to be safe
        logger.debug("psutil not available - assuming terminal %s is in use", terminal_folder)
        return True

    try:
        # Get the executable paths to check
        terminal_exe_64 = terminal_folder / "terminal64.exe"
        terminal_exe_32 = terminal_folder / "terminal.exe"

        # Normalize paths for comparison
        terminal_folder_normalized = str(terminal_folder.resolve()).lower()

        # Check all running processes
        for proc in psutil.process_iter(['name', 'exe']):
            try:
                proc_name = proc.info.get('name', '').lower()

                # Check if it's a terminal process
                if proc_name in ('terminal64.exe', 'terminal.exe'):
                    proc_exe = proc.info.get('exe')
                    if proc_exe:
                        proc_exe_normalized = str(Path(proc_exe).resolve()).lower()

                        # Check if this process is running from our terminal folder
                        if proc_exe_normalized.startswith(terminal_folder_normalized):
                            logger.debug("Found running MT5 process in %s: PID %s", terminal_folder, proc.pid)
                            return True

            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                # Process ended or we don't have permission - skip it
                continue

        logger.debug("No running MT5 process found in %s", terminal_folder)
        return False

    except Exception as error:
        logger.warning("Error checking if terminal %s is in use: %s", terminal_folder, error)
        # On error, assume it's in use to be safe
        return True


def _get_terminals_in_use() -> Set[Path]:
    """
    Get a set of all terminal folders that are currently in use.

    Returns:
        Set of terminal folder paths that have running processes
    """
    terminals_in_use = set()

    if not PSUTIL_AVAILABLE:
        logger.debug("psutil not available - cannot detect terminals in use")
        return terminals_in_use

    try:
        # Get all existing terminal folders
        all_terminals = list_all_terminals()

        # Check each terminal
        for terminal_path in all_terminals.values():
            if _is_terminal_in_use(terminal_path):
                terminals_in_use.add(terminal_path)

        logger.debug("Found %d terminals in use out of %d total",
                    len(terminals_in_use), len(all_terminals))

    except Exception as error:
        logger.warning("Error getting terminals in use: %s", error)

    return terminals_in_use


def close_all_mt5_terminals() -> int:
    """
    Close all running MT5 terminal processes.

    This function finds all running terminal64.exe and terminal.exe processes
    and terminates them gracefully.

    Returns:
        Number of terminals closed
    """
    if not PSUTIL_AVAILABLE:
        logger.warning("psutil not available - cannot close MT5 terminals")
        return 0

    closed_count = 0

    try:
        # Get all existing terminal folders to know which processes to close
        all_terminals = list_all_terminals()
        terminal_folders = set(all_terminals.values())

        # Find and close all MT5 terminal processes
        for proc in psutil.process_iter(['name', 'exe', 'pid']):
            try:
                proc_name = proc.info.get('name', '').lower()

                # Check if it's a terminal process
                if proc_name in ('terminal64.exe', 'terminal.exe'):
                    proc_exe = proc.info.get('exe')
                    if proc_exe:
                        proc_exe_path = Path(proc_exe).resolve()
                        proc_folder = proc_exe_path.parent

                        # Check if this process is running from one of our terminal folders
                        if proc_folder in terminal_folders:
                            logger.info("Closing MT5 terminal process: PID %s from %s",
                                       proc.info['pid'], proc_folder)
                            try:
                                proc.terminate()  # Try graceful termination first
                                proc.wait(timeout=5)  # Wait up to 5 seconds
                                closed_count += 1
                                logger.info("Closed MT5 terminal PID %s", proc.info['pid'])
                            except psutil.TimeoutExpired:
                                # If graceful termination fails, force kill
                                logger.warning("Force killing MT5 terminal: PID %s", proc.info['pid'])
                                proc.kill()
                                closed_count += 1
                            except Exception as kill_error:
                                logger.error("Failed to close MT5 terminal PID %s: %s",
                                           proc.info['pid'], kill_error)

            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                # Process ended or we don't have permission - skip it
                continue

        if closed_count > 0:
            logger.info("Closed %d MT5 terminal(s)", closed_count)
        else:
            logger.info("No MT5 terminals were running")

    except Exception as error:
        logger.error("Error closing MT5 terminals: %s", error)

    return closed_count


def get_or_create_mt5_path(account_id: str) -> Path:
    """
    Get or create an MT5 terminal path for a trading account.

    This function:
    1. Checks if the account already has an assigned path
    2. If not, finds the next available terminal folder number
    3. Creates a copy of the base MT5 terminal if needed
    4. Returns the path to use for MT5 initialization

    Args:
        account_id: Unique identifier for the trading account

    Returns:
        Path to the MT5 terminal executable for this account

    Raises:
        RuntimeError: If base MT5 terminal doesn't exist or copy fails
    """
    # Ensure TraderPal folder exists
    traderpal_folder = MT5_BASE_PATH.parent
    if not traderpal_folder.exists():
        logger.info("Creating TraderPal folder at: %s", traderpal_folder)
        try:
            traderpal_folder.mkdir(parents=True, exist_ok=True)
            logger.info("TraderPal folder created successfully")
        except Exception as error:
            logger.exception("Failed to create TraderPal folder: %s", error)
            raise RuntimeError(f"Failed to create TraderPal folder: {error}") from error

    # Check if account already has an assigned path
    if account_id in _account_paths:
        existing_path = _account_paths[account_id]
        # Check if it's an executable path or folder path
        if existing_path.exists():
            # If it's a folder, convert to executable path
            if existing_path.is_dir():
                terminal_exe = existing_path / "terminal64.exe"
                if not terminal_exe.exists():
                    terminal_exe = existing_path / "terminal.exe"
                if terminal_exe.exists():
                    _account_paths[account_id] = terminal_exe
                    logger.debug("Using existing MT5 executable for account %s: %s", account_id, terminal_exe)
                    return terminal_exe
            else:
                logger.debug("Using existing MT5 path for account %s: %s", account_id, existing_path)
                return existing_path

        logger.warning("Previously assigned path no longer exists for account %s: %s",
                      account_id, existing_path)
        # Remove from cache and create new one
        del _account_paths[account_id]

    # Verify base terminal exists
    if not MT5_BASE_PATH.exists():
        raise RuntimeError(
            f"Base MT5 terminal not found at {MT5_BASE_PATH}. "
            f"Please ensure the base terminal is installed."
        )

    # Get all existing terminals and check which ones are in use
    all_terminals = list_all_terminals()
    terminals_in_use = _get_terminals_in_use()

    # Try to find an existing terminal that's not in use
    for terminal_num in sorted(all_terminals.keys()):
        terminal_folder = all_terminals[terminal_num]

        # Skip if this terminal is already assigned to another account
        if terminal_folder in _account_paths.values() or str(terminal_folder / "terminal64.exe") in [str(p) for p in _account_paths.values()] or str(terminal_folder / "terminal.exe") in [str(p) for p in _account_paths.values()]:
            continue

        # Skip if terminal is in use by a running process
        if terminal_folder in terminals_in_use:
            logger.debug("Terminal %s is in use, skipping", terminal_folder)
            continue

        # Found an available terminal - reuse it!
        logger.info("Reusing existing MT5 terminal for account %s at: %s", account_id, terminal_folder)

        # Find the terminal executable
        terminal_exe = terminal_folder / "terminal64.exe"
        if not terminal_exe.exists():
            terminal_exe = terminal_folder / "terminal.exe"

        if not terminal_exe.exists():
            logger.warning("Terminal executable not found in %s, skipping", terminal_folder)
            continue

        # Cache the assignment
        _account_paths[account_id] = terminal_exe
        logger.info("Reusing MT5 executable: %s", terminal_exe)
        return terminal_exe

    # No available terminal found - create a new one
    # Find next available terminal number
    counter = 1
    while True:
        # Create path like: C:\Users\vutov\Documents\TraderPal\MT5 Terminal1
        terminal_folder = Path(f"{MT5_TERMINAL_BASE_NAME}{counter}")

        if not terminal_folder.exists():
            # Found an available slot - create the terminal
            logger.info("Creating new MT5 terminal for account %s at: %s", account_id, terminal_folder)

            try:
                # Copy the base terminal to the new location
                shutil.copytree(MT5_BASE_PATH, terminal_folder)
                logger.info("Created MT5 terminal copy at %s", terminal_folder)

                # Find the terminal executable (terminal64.exe or terminal.exe)
                terminal_exe = terminal_folder / "terminal64.exe"
                if not terminal_exe.exists():
                    terminal_exe = terminal_folder / "terminal.exe"

                if not terminal_exe.exists():
                    raise RuntimeError(
                        f"MT5 terminal executable not found in {terminal_folder}. "
                        f"Expected terminal64.exe or terminal.exe"
                    )

                # Cache the assignment (store path to executable)
                _account_paths[account_id] = terminal_exe

                logger.info("Using MT5 executable: %s", terminal_exe)
                return terminal_exe

            except Exception as error:
                logger.exception("Failed to create MT5 terminal at %s: %s", terminal_folder, error)
                raise RuntimeError(f"Failed to create MT5 terminal: {error}") from error

        # This slot is taken, try next number
        counter += 1

        # Safety check to prevent infinite loop
        if counter > 1000:
            raise RuntimeError(
                "Too many MT5 terminals (>1000). Please clean up unused terminals."
            )


def get_assigned_path(account_id: str) -> Optional[Path]:
    """
    Get the currently assigned MT5 path for an account without creating a new one.

    Args:
        account_id: Unique identifier for the trading account

    Returns:
        Path if account has an assigned terminal, None otherwise
    """
    return _account_paths.get(account_id)


def release_path(account_id: str) -> None:
    """
    Release the MT5 path assignment for an account.

    This does NOT delete the terminal folder, it just removes the assignment
    from the cache. The folder can be manually deleted if needed.

    Args:
        account_id: Unique identifier for the trading account
    """
    if account_id in _account_paths:
        path = _account_paths.pop(account_id)
        logger.info("Released MT5 path assignment for account %s: %s", account_id, path)


def cleanup_unused_terminals(keep_account_ids: set[str]) -> int:
    """
    Clean up MT5 terminal folders that are not assigned to any active account.

    Args:
        keep_account_ids: Set of account IDs that should keep their terminals

    Returns:
        Number of terminals deleted
    """
    # Get paths that should be kept
    keep_paths = {_account_paths[acc_id] for acc_id in keep_account_ids if acc_id in _account_paths}

    deleted_count = 0
    all_terminals = list_all_terminals()

    for terminal_num, terminal_path in all_terminals.items():
        if terminal_path not in keep_paths:
            try:
                logger.info("Deleting unused MT5 terminal: %s", terminal_path)
                shutil.rmtree(terminal_path)
                deleted_count += 1
                logger.info("Deleted terminal: %s", terminal_path)
            except Exception as error:
                logger.error("Failed to delete terminal %s: %s", terminal_path, error)

    return deleted_count


__all__ = [
    "get_or_create_mt5_path",
    "get_assigned_path",
    "release_path",
    "list_all_terminals",
    "cleanup_unused_terminals",
    "close_all_mt5_terminals",
]

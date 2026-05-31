"""MongoDB client for trading account management.

This module provides a client for interacting with the MongoDB server
to manage trading accounts, profiles, and tracked trades.
"""

import logging
import os
from typing import Any, Dict, List, Optional
import requests

logger = logging.getLogger(__name__)


def _normalize_backend_root_url(url: str) -> str:
    normalized = (url or "").rstrip("/")
    if normalized.endswith("/api"):
        normalized = normalized[:-4]
    return normalized


class MongoDBClient:
    """Client for interacting with MongoDB server via REST API.
    
    This client communicates with a MongoDB server that exposes a REST API
    for managing trading accounts, profiles, and tracked trades.
    """

    def __init__(self, server_url: str):
        """
        Initialize MongoDB client.

        Args:
            server_url: Base URL of the MongoDB server (e.g., https://db.tradingpal.eu)
        """
        self.server_url = _normalize_backend_root_url(server_url)
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        api_token = os.getenv("API_BEARER_TOKEN") or os.getenv("AGENT_API_TOKEN")
        if api_token:
            self.session.headers.update({"Authorization": f"Bearer {api_token}"})
        logger.info("Initialized MongoDB client for %s", self.server_url)

    def list_profiles(self) -> List[Dict[str, Any]]:
        """
        List all trading account profiles from MongoDB.

        Returns:
            List of profile dictionaries, each containing:
                - id: Account ID
                - name: Account name
                - enabled: Whether account is enabled
                - mt5_login_info: MT5 login credentials
                - mt5_settings: MT5 trading settings
        """
        try:
            url = f"{self.server_url}/api/accounts"
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            
            profiles = response.json()
            
            if not isinstance(profiles, list):
                logger.warning("Expected list of profiles, got %s", type(profiles))
                return []
            
            logger.info("Fetched %d profile(s) from MongoDB", len(profiles))
            return profiles
            
        except requests.exceptions.RequestException as error:
            logger.exception("Failed to list profiles from MongoDB: %s", error)
            return []
        except Exception as error:
            logger.exception("Unexpected error listing profiles: %s", error)
            return []

    def get_profile(self, account_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a specific trading account profile from MongoDB.

        Args:
            account_id: Account ID to fetch

        Returns:
            Profile dictionary if found, None otherwise
        """
        try:
            url = f"{self.server_url}/api/accounts/{account_id}"
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            
            profile = response.json()
            logger.debug("Fetched profile for account %s", account_id)
            return profile
            
        except requests.exceptions.HTTPError as error:
            if error.response.status_code == 404:
                logger.warning("Profile not found for account %s", account_id)
            else:
                logger.exception("Failed to get profile for account %s: %s", account_id, error)
            return None
        except requests.exceptions.RequestException as error:
            logger.exception("Failed to get profile for account %s: %s", account_id, error)
            return None
        except Exception as error:
            logger.exception("Unexpected error getting profile for account %s: %s", account_id, error)
            return None

    def update_profile(self, account_id: str, updates: Dict[str, Any]) -> bool:
        """
        Update a trading account profile in MongoDB.

        Args:
            account_id: Account ID to update
            updates: Dictionary of fields to update

        Returns:
            True if successful, False otherwise
        """
        try:
            url = f"{self.server_url}/api/accounts/{account_id}"
            response = self.session.patch(url, json=updates, timeout=10)
            response.raise_for_status()
            
            logger.debug("Updated profile for account %s", account_id)
            return True
            
        except requests.exceptions.RequestException as error:
            logger.exception("Failed to update profile for account %s: %s", account_id, error)
            return False
        except Exception as error:
            logger.exception("Unexpected error updating profile for account %s: %s", account_id, error)
            return False

    def update_account_stats(self, account_id: str, stats: Dict[str, float]) -> bool:
        """
        Update account statistics in MongoDB.

        Args:
            account_id: Account ID to update
            stats: Dictionary of statistics to update, containing:
                - balance: Account balance
                - equity: Account equity
                - margin: Used margin
                - free_margin: Free margin
                - margin_level: Margin level percentage

        Returns:
            True if successful, False otherwise
        """
        try:
            url = f"{self.server_url}/api/accounts/{account_id}/stats"
            response = self.session.put(url, json=stats, timeout=30)
            response.raise_for_status()

            logger.debug("Updated stats for account %s", account_id)
            return True

        except requests.exceptions.RequestException as error:
            logger.exception("Failed to update stats for account %s: %s", account_id, error)
            return False
        except Exception as error:
            logger.exception("Unexpected error updating stats for account %s: %s", account_id, error)
            return False

    def post_history_snapshot(self, account_id: str, snapshot: Dict[str, Any]) -> bool:
        """
        Push an MT5 account history snapshot to the backend agent history endpoint.

        Args:
            account_id: Backend trading account ID
            snapshot: Serialized MT5 account/history payload

        Returns:
            True if successful, False otherwise
        """
        try:
            url = f"{self.server_url}/api/agents/history/{account_id}/snapshots"
            response = self.session.post(url, json=snapshot, timeout=60)
            response.raise_for_status()

            logger.debug("Posted MT5 history snapshot for account %s", account_id)
            return True

        except requests.exceptions.RequestException as error:
            logger.exception("Failed to post history snapshot for account %s: %s", account_id, error)
            return False
        except Exception as error:
            logger.exception("Unexpected error posting history snapshot for account %s: %s", account_id, error)
            return False

    def update_tracked_trade_ticket(
        self,
        account_id: str,
        trade_id: str,
        ticket: int,
        volume: float,
        deal: Optional[int] = None,
        order: Optional[int] = None,
        request_id: Optional[int] = None,
        entry_price: Optional[float] = None,
    ) -> bool:
        """
        Update the MT5 ticket associated with a tracked trade.

        Args:
            account_id: Account ID
            trade_id: Trade identifier supplied by the backend
            ticket: MT5 order ticket to associate with the tracked trade
            volume: Volume to associate with the tracked trade
            deal: MT5 deal ID (transaction ID)
            order: MT5 order ID
            request_id: MT5 API request ID
            entry_price: Entry price of the trade

        Returns:
            True if successful, False otherwise
        """
        try:
            url = f"{self.server_url}/api/trades/{trade_id}/update-ticket"
            payload = {
                "accountId": account_id,
                "ticket": ticket,
                "volume": volume,
            }

            # Add optional fields if provided
            if deal is not None:
                payload["deal"] = deal
            if order is not None:
                payload["order"] = order
            if request_id is not None:
                payload["requestId"] = request_id
            if entry_price is not None:
                payload["entryPrice"] = entry_price
            logger.info(
                "Sending update-ticket payload: %s",
                payload,
            )
            logger.info(
                "Updating tracked trade ticket account=%s trade=%s ticket=%s",
                account_id,
                trade_id,
                ticket,
            )
            response = self.session.put(url, json=payload, timeout=30)
            response.raise_for_status()

            logger.debug(
                "Updated tracked trade %s with ticket %s for account %s",
                trade_id,
                ticket,
                account_id,
            )
            return True

        except requests.exceptions.RequestException as error:
            logger.exception(
                "Failed to update ticket %s for tracked trade %s (account %s): %s",
                ticket,
                trade_id,
                account_id,
                error,
            )
            return False
        except Exception as error:
            logger.exception(
                "Unexpected error updating ticket %s for tracked trade %s (account %s): %s",
                ticket,
                trade_id,
                account_id,
                error,
            )
            return False

    def close_trade(
        self,
        ticket: int,
        profit: float,
        commission: float,
        swap: float,
        close_price: float,
        closing_volume: float,
        account_id: str,
        account_object_id: Optional[str] = None,
    ) -> bool:
        """
        Close a trade by ticket with profit/commission/swap details.

        Args:
            ticket: MT5 order ticket
            profit: Profit/loss amount
            commission: Commission amount
            swap: Swap amount
            close_price: Price at which the trade was closed
            closing_volume: Volume amount that was closed
            account_id: Account ID (string identifier)
            account_object_id: MongoDB ObjectId of the account (optional, will be fetched if not provided)

        Returns:
            True if successful, False otherwise
        """
        # Get account ObjectId if not provided
        if account_object_id is None:
            profile = self.get_profile(account_id)
            if profile and "_id" in profile:
                account_object_id = str(profile["_id"])
            else:
                logger.warning("Could not fetch account ObjectId for account %s", account_id)
                return False

        # Fetch open trades to find the trade_id for this ticket
        open_trades = self.get_open_trades(account_id)
        if open_trades is None:
            logger.warning("Could not fetch open trades for account %s", account_id)
            return False

        logger.info("Account object id: %s", account_object_id)
        logger.info("Trades from get_open_trades for account %s: %s", account_id, open_trades)

        trade_id = None
        for trade in open_trades:
            if trade.get("ticket") == ticket:
                trade_id = trade.get("id") or trade.get("_id")
                break

        if trade_id is None:
            logger.warning("Could not find trade_id for ticket %s in open trades for account %s", ticket, account_id)
            return False

        try:
            url = f"{self.server_url}/api/trades/{trade_id}/closeTrade"
            payload = {
                "profit": profit,
                "commission": commission,
                "swap": swap,
                "close_price": close_price,
                "closing_volume": closing_volume,
                "accountId": account_object_id,
            }
            logger.info(
                "Closing trade ticket=%s trade_id=%s account=%s accountId=%s profit=%.2f commission=%.2f swap=%.2f close_price=%.5f closing_volume=%.2f",
                ticket,
                trade_id,
                account_id,
                account_object_id,
                profit,
                commission,
                swap,
                close_price,
                closing_volume,
            )
            print(f"Console log: Sending PUT request to: {url} with data - profit: {profit}, commission: {commission}, swap: {swap}, close_price: {close_price}, closing_volume: {closing_volume}, accountId: {account_object_id}")
            logger.info(
                "Sending PUT request to: %s with payload: %s",
                url,
                payload,
            )
            response = self.session.put(url, json=payload, timeout=10)
            response.raise_for_status()

            logger.debug(
                "Closed trade ticket=%s for account %s",
                ticket,
                account_id,
            )
            return True

        except requests.exceptions.RequestException as error:
            logger.exception(
                "Failed to close trade ticket %s (account %s): %s",
                ticket,
                account_id,
                error,
            )
            return False
        except Exception as error:
            logger.exception(
                "Unexpected error closing trade ticket %s (account %s): %s",
                ticket,
                account_id,
                error,
            )
            return False

    def get_open_trades(self, account_id: str) -> Optional[List[Dict[str, Any]]]:
        """
        Get open trades for a specific account.

        Args:
            account_id: Account ID

        Returns:
            List of open trades if successful, None otherwise
        """
        try:
            # Get account ObjectId
            profile = self.get_profile(account_id)
            if not profile or "_id" not in profile:
                logger.warning("Could not fetch account ObjectId for account %s", account_id)
                return None

            account_object_id = str(profile["_id"])

            url = f"{self.server_url}/api/trades/{account_object_id}/trades/open"
            response = self.session.get(url, timeout=10)
            response.raise_for_status()

            trades = response.json()

            if not isinstance(trades, list):
                logger.warning("Expected list of trades for account %s, got %s", account_id, type(trades))
                return []

            logger.debug("Fetched %d open trades for account %s", len(trades), account_id)
            return trades

        except requests.exceptions.HTTPError as error:
            if error.response.status_code == 404:
                logger.debug("No open trades found for account %s", account_id)
                return []
            else:
                logger.exception("Failed to get open trades for account %s: %s", account_id, error)
                return None
        except requests.exceptions.RequestException as error:
            logger.exception("Failed to get open trades for account %s: %s", account_id, error)
            return None
        except Exception as error:
            logger.exception("Unexpected error getting open trades for account %s: %s", account_id, error)
            return None

    def report_error(
        self,
        trading_account_id: str,
        message: str,
        code: str,
    ) -> bool:
        """
        Report an error to the backend.

        Args:
            trading_account_id: Account ID where the error occurred
            message: Error message
            code: Error code

        Returns:
            True if successful, False otherwise
        """
        try:
            url = f"{self.server_url}/api/errors"
            payload = {
                "tradingAccountId": trading_account_id,
                "message": message,
                "code": code,
            }
            logger.info(
                "Reporting error account=%s code=%s message=%s",
                trading_account_id,
                code,
                message,
            )
            response = self.session.post(url, json=payload, timeout=30)
            response.raise_for_status()

            logger.debug(
                "Error reported for account %s",
                trading_account_id,
            )
            return True

        except requests.exceptions.RequestException as error:
            logger.exception(
                "Failed to report error for account %s: %s",
                trading_account_id,
                error,
            )
            return False
        except Exception as error:
            logger.exception(
                "Unexpected error reporting error for account %s: %s",
                trading_account_id,
                error,
            )
            return False

    def close(self) -> None:
        """Close the MongoDB client session."""
        try:
            self.session.close()
            logger.debug("Closed MongoDB client session")
        except Exception as error:
            logger.exception("Error closing MongoDB client session: %s", error)


__all__ = ["MongoDBClient"]

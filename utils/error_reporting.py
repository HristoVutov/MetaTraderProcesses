"""Error reporting utilities for MetaTrader Processes service.

This module handles:
- Reporting errors to the API
- Formatting error data for API requests
"""

import logging
import os
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


def _normalize_backend_root_url(url: str) -> str:
    normalized = (url or "").rstrip("/")
    if normalized.endswith("/api"):
        normalized = normalized[:-4]
    return normalized


def _api_headers() -> Dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    api_token = os.getenv("API_BEARER_TOKEN") or os.getenv("AGENT_API_TOKEN")
    if api_token:
        headers["Authorization"] = f"Bearer {api_token}"
    return headers


def report_error(
    api_base_url: str,
    trading_account_id: str,
    message: str,
    code: Optional[str] = None,
    trade_id: Optional[str] = None,
) -> bool:
    """
    Report an error to the API.

    Args:
        api_base_url: Base URL of the API
        trading_account_id: Trading account ID
        message: Error message
        code: Error code (optional)
        trade_id: Trade ID (optional, for trade-related errors)

    Returns:
        True if error was reported successfully, False otherwise
    """
    url = f"{_normalize_backend_root_url(api_base_url)}/api/errors"  # Using plural form - the endpoint that actually works
    payload = {
        "tradingAccountId": trading_account_id,
        "message": message,
    }

    if code:
        payload["code"] = code
    if trade_id:
        payload["tradeId"] = trade_id

    logger.info("Sending error report: url=%s account=%s message=%s code=%s", 
                url, trading_account_id, message, code or 'n/a')

    try:
        headers = _api_headers()
        logger.info("Making POST request to: %s", url)
        logger.info("Payload: %s", payload)
        logger.info("Headers configured: %s", sorted(headers.keys()))
        
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        logger.info("Response status: %s", response.status_code)
        logger.info("Response text: %s", response.text)
        
        if response.status_code == 201:
            logger.info("Error reported successfully: account=%s message=%s", trading_account_id, message)
            return True
        else:
            logger.error(
                "Failed to report error: account=%s status=%s response=%s",
                trading_account_id,
                response.status_code,
                response.text,
            )
            return False

    except Exception as error:
        logger.exception("Exception while reporting error: account=%s message=%s. Error: %s", trading_account_id, message, str(error))
        return False


def update_account_status(
    api_base_url: str,
    account_id: str,
    status: str,
) -> bool:
    """
    Update the status of a trading account.

    Args:
        api_base_url: Base URL of the API
        account_id: Trading account ID
        status: New status value (e.g., "Running", "Stopped")

    Returns:
        True if status was updated successfully, False otherwise
    """
    url = f"{_normalize_backend_root_url(api_base_url)}/api/accounts/{account_id}/status"
    payload = {
        "status": status,
    }

    logger.info("Updating account status: url=%s account=%s status=%s", 
                url, account_id, status)

    try:
        headers = _api_headers()
        
        response = requests.put(url, json=payload, headers=headers, timeout=30)
        logger.info("Response status: %s", response.status_code)
        
        if response.status_code in [200, 201, 204]:
            logger.info("Account status updated successfully: account=%s status=%s", account_id, status)
            return True
        else:
            logger.error(
                "Failed to update account status: account=%s status_code=%s response=%s",
                account_id,
                response.status_code,
                response.text,
            )
            return False

    except Exception as error:
        logger.exception("Exception while updating account status: account=%s status=%s. Error: %s", 
                        account_id, status, str(error))
        return False


__all__ = ["report_error", "update_account_status"]

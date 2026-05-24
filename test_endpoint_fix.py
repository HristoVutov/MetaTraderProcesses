#!/usr/bin/env python3
"""
Test script to verify the correct endpoint and approach.
"""

import asyncio
import logging
import sys
from pathlib import Path

# Add current directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

import aiohttp
import requests

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

async def test_correct_endpoint():
    """Test both endpoints to see which one works"""
    
    # Test with plural endpoint
    url_plurals = "https://db.tradingpal.eu/api/errors"
    payload = {
        "tradingAccountId": "test_account",
        "message": "Test error message",
        "code": "TEST_ENDPOINT"
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    
    logger.info("Testing /api/errors (plural) endpoint...")
    logger.info(f"URL: {url_plurals}")
    
    try:
        # Test async approach first
        async with aiohttp.ClientSession() as session:
            async with session.post(url_plurals, json=payload, headers=headers) as response:
                logger.info(f"Async response status: {response.status}")
                response_text = await response.text()
                logger.info(f"Async response: {response_text[:200]}...")
                return response.status in [200, 201], "async", response.status, response_text
    except Exception as e:
        logger.error(f"Async test failed: {e}")
        return False, "async", None, str(e)
    
    # Test sync approach
    try:
        response = requests.post(url_plurals, json=payload, headers=headers, timeout=10)
        logger.info(f"Sync response status: {response.status_code}")
        logger.info(f"Sync response: {response.text[:200]}...")
        return True, "sync", response.status_code, response.text
    except Exception as e:
        logger.error(f"Sync test failed: {e}")
        return False, "sync", None, str(e)

async def main():
    """Test the correct endpoint"""
    logger.info("Testing correct endpoint: /api/errors (plural)")
    logger.info("=" * 50)
    
    success, method, status, response = await test_correct_endpoint()
    
    logger.info("\n" + "=" * 50)
    if success:
        logger.info(f"✅ SUCCESS: {method} approach works with status {status}")
    else:
        logger.info(f"❌ FAILED: {method} approach failed with status {status}")
        logger.info(f"Response: {response}")

if __name__ == "__main__":
    asyncio.run(main())
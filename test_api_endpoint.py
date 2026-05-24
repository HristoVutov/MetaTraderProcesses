#!/usr/bin/env python3
"""
Test script to verify the API endpoint with both requests (sync) and aiohttp (async)
to identify why error_reporting.py requests aren't reaching the server.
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

async def test_async_error_reporting():
    """Test the async aiohttp approach used in error_reporting.py"""
    url = "https://db.tradingpal.eu/api/error"
    payload = {
        "tradingAccountId": "test_account",
        "message": "Test async error message",
        "code": "TEST_ASYNC"
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    
    logger.info("Testing ASYNC approach with aiohttp...")
    logger.info(f"URL: {url}")
    logger.info(f"Payload: {payload}")
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, headers=headers) as response:
                logger.info(f"Async response status: {response.status}")
                response_text = await response.text()
                logger.info(f"Async response: {response_text}")
                return response.status == 201
    except Exception as e:
        logger.error(f"Async test failed: {e}")
        return False

def test_sync_error_reporting():
    """Test the sync requests approach used in mongodb_client.py"""
    url = "https://db.tradingpal.eu/api/error"
    payload = {
        "tradingAccountId": "test_account",
        "message": "Test sync error message",
        "code": "TEST_SYNC"
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    
    logger.info("Testing SYNC approach with requests...")
    logger.info(f"URL: {url}")
    logger.info(f"Payload: {payload}")
    
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        logger.info(f"Sync response status: {response.status_code}")
        logger.info(f"Sync response: {response.text}")
        return response.status_code == 201
    except Exception as e:
        logger.error(f"Sync test failed: {e}")
        return False

async def main():
    """Run both tests to compare approaches"""
    logger.info("=" * 50)
    logger.info("API ENDPOINT TESTING")
    logger.info("=" * 50)
    
    # Test sync approach first
    logger.info("\n1. Testing SYNC approach (like mongodb_client.py)...")
    sync_result = test_sync_error_reporting()
    logger.info(f"Sync test result: {'SUCCESS' if sync_result else 'FAILED'}")
    
    # Test async approach
    logger.info("\n2. Testing ASYNC approach (like error_reporting.py)...")
    async_result = await test_async_error_reporting()
    logger.info(f"Async test result: {'SUCCESS' if async_result else 'FAILED'}")
    
    # Summary
    logger.info("\n" + "=" * 50)
    logger.info("SUMMARY")
    logger.info("=" * 50)
    logger.info(f"Sync (requests):    {'✓ WORKING' if sync_result else '✗ FAILED'}")
    logger.info(f"Async (aiohttp):    {'✓ WORKING' if async_result else '✗ FAILED'}")
    
    if sync_result and not async_result:
        logger.info("\n🔧 RECOMMENDATION: Use requests library instead of aiohttp for error reporting")
    elif async_result and not sync_result:
        logger.info("\n🔧 RECOMMENDATION: Check if server has async compatibility issues")
    elif not sync_result and not async_result:
        logger.info("\n🔧 RECOMMENDATION: Check API endpoint URL and server availability")
    else:
        logger.info("\n✅ Both approaches work - check event loop context in your application")

if __name__ == "__main__":
    asyncio.run(main())
#!/usr/bin/env python3
"""
Test script to check error endpoint with correct account ID format.
"""

import logging
import sys
from pathlib import Path

# Add current directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

import requests

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_correct_account_id():
    """Test /api/errors with correct account ID format"""
    base_url = "https://db.tradingpal.eu"
    
    # First, get a real account ID from the working endpoint
    logger.info("Getting real account ID from /api/accounts...")
    try:
        response = requests.get(f"{base_url}/api/accounts", timeout=5)
        if response.status_code == 200:
            accounts = response.json()
            if accounts and len(accounts) > 0:
                real_account_id = accounts[0].get('_id')
                logger.info(f"Found real account ID: {real_account_id}")
            else:
                logger.warning("No accounts found, using test ID")
                real_account_id = "69077f954706a7fbc8b983bf"  # From the response we saw
        else:
            logger.warning(f"Failed to get accounts, using test ID")
            real_account_id = "69077f954706a7fbc8b983bf"  # From the response we saw
    except Exception as e:
        logger.warning(f"Error getting accounts: {e}")
        real_account_id = "69077f954706a7fbc8b983bf"  # From the response we saw
    
    # Test /api/errors with correct account ID
    url = f"{base_url}/api/errors"
    
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    
    payload = {
        "tradingAccountId": real_account_id,
        "message": "Test error message with correct account ID",
        "code": "TEST_CORRECT_ID"
    }
    
    logger.info(f"\nTesting /api/errors with correct account ID: {real_account_id}")
    logger.info(f"URL: {url}")
    logger.info(f"Payload: {payload}")
    
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        logger.info(f"Status: {response.status_code}")
        logger.info(f"Response: {response.text}")
        
        if response.status_code == 201:
            logger.info("✅ SUCCESS! The /api/errors endpoint works with correct account ID!")
            return True
        elif response.status_code == 200:
            logger.info("✅ SUCCESS! The /api/errors endpoint works!")
            return True
        elif response.status_code == 400:
            logger.info("⚠️  Bad Request - check payload format")
            return False
        else:
            logger.info(f"⚠️  Unexpected status: {response.status_code}")
            return False
            
    except Exception as e:
        logger.error(f"❌ Request failed: {e}")
        return False

def main():
    """Test with correct account ID"""
    logger.info("=" * 60)
    logger.info("TESTING /api/errors WITH CORRECT ACCOUNT ID")
    logger.info("=" * 60)
    
    success = test_correct_account_id()
    
    logger.info("\n" + "=" * 60)
    if success:
        logger.info("🎉 CONCLUSION: /api/errors works! Update error_reporting.py to use this endpoint.")
    else:
        logger.info("💥 Still having issues - may need authentication or different payload format")
    logger.info("=" * 60)

if __name__ == "__main__":
    main()
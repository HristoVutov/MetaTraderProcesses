#!/usr/bin/env python3
"""
Test script to check which endpoints actually work on the server.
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

def test_endpoints():
    """Test various endpoints to see which ones work"""
    base_url = "https://db.tradingpal.eu"
    
    # Test endpoints that mongodb_client.py uses successfully
    test_endpoints = [
        "/api/accounts",
        "/api/trades/test123/update-ticket", 
        "/api/trades/test123/closeTrade",
    ]
    
    for endpoint in test_endpoints:
        url = f"{base_url}{endpoint}"
        logger.info(f"\nTesting endpoint: {url}")
        
        try:
            response = requests.get(url, timeout=5)
            logger.info(f"Status: {response.status_code}")
            logger.info(f"Response: {response.text[:200]}...")
            
            if response.status_code == 200:
                logger.info("✅ SUCCESS")
            elif response.status_code == 404:
                logger.info("❌ Not Found")
            elif response.status_code == 401:
                logger.info("🔒 Unauthorized (but endpoint exists)")
            elif response.status_code == 403:
                logger.info("🚫 Forbidden")
            else:
                logger.info(f"⚠️  Unexpected status: {response.status_code}")
                
        except Exception as e:
            logger.error(f"❌ Request failed: {e}")

def main():
    """Test what endpoints actually work"""
    logger.info("=" * 60)
    logger.info("TESTING WHICH ENDPOINTS WORK ON SERVER")
    logger.info("=" * 60)
    
    test_endpoints()
    
    logger.info("\n" + "=" * 60)
    logger.info("Based on these results, we can determine the correct error endpoint")
    logger.info("=" * 60)

if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""
Test script to check error endpoints with POST (since mongodb_client.py uses POST).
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

def test_error_endpoints():
    """Test error endpoints with POST"""
    base_url = "https://db.tradingpal.eu"
    
    # Test different error endpoint variations
    test_endpoints = [
        "/api/error",       # Singular (what mongodb_client.py uses)
        "/api/errors",      # Plural 
        "/api/report-error", 
        "/api/report_error",
        "/api/log-error",
        "/api/log_error"
    ]
    
    # Same headers as mongodb_client.py
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    
    payload = {
        "tradingAccountId": "test_account",
        "message": "Test error message",
        "code": "TEST_ERROR"
    }
    
    for endpoint in test_endpoints:
        url = f"{base_url}{endpoint}"
        logger.info(f"\nTesting POST endpoint: {url}")
        
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=5)
            logger.info(f"Status: {response.status_code}")
            logger.info(f"Response: {response.text[:200]}...")
            
            if response.status_code == 201:
                logger.info("✅ SUCCESS - CREATED!")
                return endpoint  # Found working endpoint
            elif response.status_code == 200:
                logger.info("✅ SUCCESS - OK!")
                return endpoint
            elif response.status_code == 401:
                logger.info("🔒 Unauthorized (but endpoint exists)")
            elif response.status_code == 403:
                logger.info("🚫 Forbidden (but endpoint exists)")
            elif response.status_code == 404:
                logger.info("❌ Not Found")
            else:
                logger.info(f"⚠️  Status: {response.status_code}")
                
        except Exception as e:
            logger.error(f"❌ Request failed: {e}")
    
    return None

def main():
    """Test error endpoints with POST"""
    logger.info("=" * 60)
    logger.info("TESTING ERROR ENDPOINTS WITH POST")
    logger.info("=" * 60)
    
    working_endpoint = test_error_endpoints()
    
    logger.info("\n" + "=" * 60)
    if working_endpoint:
        logger.info(f"🎉 FOUND WORKING ENDPOINT: {working_endpoint}")
        logger.info("This is the correct endpoint to use in error_reporting.py")
    else:
        logger.info("💥 NO WORKING ERROR ENDPOINT FOUND")
        logger.info("The error reporting endpoint may not exist or requires different authentication")
    logger.info("=" * 60)

if __name__ == "__main__":
    main()
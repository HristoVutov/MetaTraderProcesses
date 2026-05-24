#!/usr/bin/env python3
"""
Test script to verify the fixed error_reporting.py works with requests library.
"""

import logging
import sys
from pathlib import Path

# Add current directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

from utils.error_reporting import report_error

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_fixed_error_reporting():
    """Test the fixed synchronous error reporting function"""
    url = "https://db.tradingpal.eu/api/error"
    
    logger.info("Testing FIXED error_reporting.py...")
    logger.info(f"API URL: {url}")
    
    # Test the fixed function
    result = report_error(
        api_base_url="https://db.tradingpal.eu",
        trading_account_id="test_account",
        message="Test error message from fixed function",
        code="TEST_FIXED"
    )
    
    logger.info(f"Result: {result}")
    
    if result:
        logger.info("✅ SUCCESS: Fixed error reporting is working!")
    else:
        logger.info("❌ FAILED: Fixed error reporting failed")
    
    return result

def main():
    """Test the fixed implementation"""
    logger.info("=" * 50)
    logger.info("TESTING FIXED ERROR REPORTING")
    logger.info("=" * 50)
    
    success = test_fixed_error_reporting()
    
    logger.info("\n" + "=" * 50)
    if success:
        logger.info("🎉 CONCLUSION: The fix worked! Error reporting should now work in your application.")
    else:
        logger.info("💥 CONCLUSION: The fix didn't work. There may be server-side issues.")
    logger.info("=" * 50)

if __name__ == "__main__":
    main()
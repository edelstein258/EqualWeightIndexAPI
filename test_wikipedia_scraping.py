#!/usr/bin/env python3
"""
Test the Wikipedia S&P 500 scraping functionality with a real HTTP call.
This validates that our scraping logic works with the actual Wikipedia page.
"""
import sys
from pathlib import Path

# Add the scripts directory to path
sys.path.append(str(Path(__file__).parent / "scripts"))

from data_acquisition import DataAcquisitionService
from unittest.mock import patch, Mock

def test_real_wikipedia_scraping():
    """Test Wikipedia scraping with real HTTP call."""
    print("🌐 Testing Wikipedia S&P 500 scraping...")
    
    # Create service with mocked database dependencies
    with patch('data_acquisition.get_settings') as mock_settings, \
         patch('data_acquisition.get_db') as mock_db:
        
        mock_settings.return_value = Mock()
        mock_db.return_value = Mock()
        
        service = DataAcquisitionService()
        
        # Test real Wikipedia call
        try:
            symbols = service._fetch_sp500_constituents()
            
            print(f"✅ Successfully scraped {len(symbols)} S&P 500 symbols")
            print(f"📊 First 10 symbols: {symbols[:10]}")
            print(f"🔍 Sample symbols found: {', '.join(symbols[:20])}")
            
            # Validate results
            if len(symbols) >= 400:
                print(f"✅ Symbol count looks good: {len(symbols)} (expected ~500)")
            else:
                print(f"⚠️  Lower symbol count than expected: {len(symbols)} (expected ~500)")
            
            # Check for well-known symbols
            expected_symbols = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'META', 'NVDA']
            found_symbols = [s for s in expected_symbols if s in symbols]
            
            print(f"🎯 Well-known symbols found: {found_symbols}")
            
            if len(found_symbols) >= 5:
                print("✅ Wikipedia scraping working correctly!")
                return True
            else:
                print("❌ Missing expected symbols - scraping may have issues")
                return False
                
        except Exception as e:
            print(f"❌ Wikipedia scraping failed: {e}")
            return False

if __name__ == "__main__":
    success = test_real_wikipedia_scraping()
    if not success:
        sys.exit(1)
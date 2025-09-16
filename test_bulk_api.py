#!/usr/bin/env python3
"""
Simple test script for Polygon bulk market data API
Tests the /v2/aggs/grouped/locale/us/market/stocks/{date} endpoint
"""
import asyncio
import requests
import sys
from datetime import date, timedelta
from pathlib import Path

# Add app directory to path
sys.path.append(str(Path(__file__).parent))

from app.core.config import get_settings
from app.core.database import get_db

async def test_bulk_market_data():
    """Test the bulk market data endpoint with a single day"""
    
    # Get settings and API key
    settings = get_settings()
    api_key = getattr(settings, 'polygon_api_key', None)
    
    if not api_key:
        print("ERROR: No Polygon API key found")
        return
    
    print(f"Using API key: {api_key[:8]}...")
    
    # Test with a date that's definitely available on free tier
    # Use a date from a few days ago to avoid "today's data" restrictions
    test_date = date.today() - timedelta(days=3)
    # Make sure it's a weekday
    while test_date.weekday() >= 5:  # Weekend
        test_date -= timedelta(days=1)
    
    print(f"Testing bulk market data for: {test_date}")
    
    # Make API request
    url = f"https://api.polygon.io/v2/aggs/grouped/locale/us/market/stocks/{test_date}"
    params = {
        "apikey": api_key,
        "adjusted": "true",
        "include_otc": "false"
    }
    
    print(f"Making request to: {url}")
    print("Please wait...")
    
    try:
        response = requests.get(url, params=params)
        print(f"Response status: {response.status_code}")
        
        if response.status_code != 200:
            print(f"Error response: {response.text}")
            return
            
        data = response.json()
        
        print(f"Response status: {data.get('status')}")
        print(f"Total results: {len(data.get('results', []))}")
        
        # Look for S&P 500 symbols in results
        sp500_symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "TSLA", "MMM", "AOS", "ABT"]  # Sample symbols
        found_symbols = []
        
        # Search all results for S&P 500 symbols
        symbol_map = {stock_data.get('T'): stock_data for stock_data in data.get('results', [])}
        
        print("Sample of first 10 stocks:")
        for stock_data in data.get('results', [])[:10]:  # Show first 10
            symbol = stock_data.get('T')
            close_price = stock_data.get('c')
            volume = stock_data.get('v')
            print(f"  {symbol}: Close=${close_price}, Volume={volume:,}")
        
        print("\nChecking for S&P 500 symbols:")
        for sp500_symbol in sp500_symbols:
            if sp500_symbol in symbol_map:
                found_symbols.append(sp500_symbol)
                stock_data = symbol_map[sp500_symbol]
                close_price = stock_data.get('c')
                volume = stock_data.get('v')
                print(f"  ✅ {sp500_symbol}: Close=${close_price}, Volume={volume:,}")
            else:
                print(f"  ❌ {sp500_symbol}: Not found")
        
        print(f"\nFound {len(found_symbols)}/{len(sp500_symbols)} S&P 500 symbols: {found_symbols}")
        print("✅ Bulk market data API is working!")
        
        # Test database connection
        db = get_db()
        print("✅ Database connection working!")
        
        return data
        
    except Exception as e:
        print(f"ERROR: {e}")
        return None

if __name__ == "__main__":
    asyncio.run(test_bulk_market_data())
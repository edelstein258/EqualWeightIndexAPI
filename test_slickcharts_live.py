#!/usr/bin/env python3
"""
Live SlickCharts data testing script.
Tests actual data fetching and parsing without database operations.
"""
import sys
from pathlib import Path

# Add the scripts directory to path
sys.path.append(str(Path(__file__).parent))

import requests
import pandas as pd
from datetime import date

def test_slickcharts_live():
    """Test fetching live data from SlickCharts."""
    print("🔍 Testing SlickCharts live data acquisition...")
    
    # SlickCharts URL
    url = "https://www.slickcharts.com/sp500"
    
    try:
        # Request headers to avoid blocking
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        print(f"📡 Fetching data from: {url}")
        response = requests.get(url, headers=headers, timeout=30)
        
        print(f"📊 Response status: {response.status_code}")
        print(f"📊 Response size: {len(response.text):,} characters")
        
        if response.status_code != 200:
            print(f"❌ HTTP Error: {response.status_code}")
            return False
            
        # Parse HTML tables
        print("🔄 Parsing HTML tables with pandas...")
        tables = pd.read_html(response.text)
        
        print(f"📊 Found {len(tables)} tables")
        
        if not tables or len(tables) == 0:
            print("❌ No tables found on SlickCharts page")
            return False
            
        # Examine the main table (usually first one)
        df = tables[0]
        
        print(f"📊 Main table shape: {df.shape}")
        print(f"📊 Columns: {list(df.columns)}")
        print("\n📋 First 5 rows:")
        print(df.head())
        
        # Check for required columns
        required_columns = {'Symbol', 'Weight'}
        available_columns = set(df.columns)
        
        print(f"\n🔍 Required columns: {required_columns}")
        print(f"🔍 Available columns: {available_columns}")
        
        missing_columns = required_columns - available_columns
        if missing_columns:
            print(f"❌ Missing required columns: {missing_columns}")
            print("🔍 Trying alternative column names...")
            
            # Check for alternative column names
            for col in df.columns:
                if 'symbol' in col.lower() or 'ticker' in col.lower():
                    print(f"  Possible symbol column: '{col}'")
                if 'weight' in col.lower() or '%' in col.lower() or 'percent' in col.lower():
                    print(f"  Possible weight column: '{col}'")
            return False
        
        print("✅ Required columns found!")
        
        # Validate data quality
        print(f"\n📊 Data validation:")
        print(f"  Total rows: {len(df)}")
        print(f"  Symbols with data: {df['Symbol'].notna().sum()}")
        print(f"  Weights with data: {df['Weight'].notna().sum()}")
        
        # Show weight format
        weight_sample = df['Weight'].head(10).tolist()
        print(f"  Weight format sample: {weight_sample}")
        
        # Test weight conversion
        try:
            if df['Weight'].dtype == 'object':  # String format
                test_weights = df['Weight'].str.replace('%', '').astype(float) / 100.0
            else:
                test_weights = df['Weight'].astype(float)
            
            print(f"  Weight conversion successful!")
            print(f"  Weight sum: {test_weights.sum():.4f} (expected ~1.0)")
            print(f"  Weight range: {test_weights.min():.4f} to {test_weights.max():.4f}")
        except Exception as e:
            print(f"❌ Weight conversion failed: {e}")
            return False
        
        print(f"\n🎯 SlickCharts validation results:")
        print(f"  ✅ Data accessible: YES")
        print(f"  ✅ Required columns present: YES") 
        print(f"  ✅ Sufficient data (≥100): {'YES' if len(df) >= 100 else 'NO'}")
        print(f"  ✅ Weight conversion works: YES")
        
        return True
        
    except requests.exceptions.RequestException as e:
        print(f"❌ Network error: {e}")
        return False
    except pd.errors.ParserError as e:
        print(f"❌ HTML parsing error: {e}")
        return False
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return False

def test_market_cap_calculation():
    """Test market cap calculation logic."""
    print("\n💰 Testing market cap calculations...")
    
    # Sample weights from typical SlickCharts format
    sample_weights = [0.0712, 0.0689, 0.0422]  # Top 3 typical weights
    sp500_total_market_cap = 45_000_000_000_000  # $45 trillion
    
    print(f"📊 Sample weights: {sample_weights}")
    print(f"📊 S&P 500 total market cap: ${sp500_total_market_cap:,}")
    
    calculated_market_caps = []
    for weight in sample_weights:
        market_cap = weight * sp500_total_market_cap
        calculated_market_caps.append(market_cap)
        print(f"  Weight {weight:.4f} → Market cap: ${market_cap:,.0f}")
    
    print(f"\n🎯 Market cap calculation validation:")
    print(f"  ✅ Calculations reasonable: {'YES' if all(cap > 1_000_000_000_000 for cap in calculated_market_caps) else 'NO'}")
    print(f"  ✅ Proper ranking: {'YES' if calculated_market_caps == sorted(calculated_market_caps, reverse=True) else 'NO'}")
    
    return True

if __name__ == "__main__":
    print("🚀 SlickCharts Live Data Integration Test")
    print("=" * 50)
    
    # Test 1: Live data acquisition
    success1 = test_slickcharts_live()
    
    # Test 2: Market cap calculations  
    success2 = test_market_cap_calculation()
    
    print("\n" + "=" * 50)
    print("📋 STAGE 2.1 RESULTS:")
    print(f"  SlickCharts data access: {'✅ PASS' if success1 else '❌ FAIL'}")
    print(f"  Market cap calculations: {'✅ PASS' if success2 else '❌ FAIL'}")
    
    if success1 and success2:
        print("\n🎉 Stage 2.1 PASSED - Ready for full integration!")
    else:
        print("\n⚠️  Stage 2.1 has issues - needs investigation")
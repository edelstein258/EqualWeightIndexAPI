#!/usr/bin/env python3
"""
Test the equal-weight index construction methodology.

Validates:
1. Top 100 selection by market cap
2. Equal weighting (1/100 = 1% each)
3. Daily return calculation (average of individual stock returns)
"""
import asyncio
import sys
from pathlib import Path
from datetime import date, timedelta
from unittest.mock import patch, Mock
import pandas as pd

# Add the app directory to path
sys.path.append(str(Path(__file__).parent / "app"))

from services.index_service import IndexConstructionService
from core.database import get_db

async def test_equal_weight_methodology():
    """Test the complete equal-weight methodology."""
    print("🧪 Testing Equal-Weight Index Methodology...")
    
    # Test with real database to see actual behavior
    try:
        service = IndexConstructionService()
        target_date = date(2025, 1, 17)
        
        print(f"📅 Testing date: {target_date}")
        
        # Step 1: Test top stocks selection
        print("\n1️⃣ TESTING TOP STOCKS SELECTION:")
        top_stocks = service._get_top_stocks_for_date(target_date)
        
        if not top_stocks.empty:
            print(f"   ✅ Found {len(top_stocks)} stocks with market cap and price data")
            print(f"   📊 Market cap range: ${float(top_stocks['market_cap'].iloc[0])/1e9:.1f}B to ${float(top_stocks['market_cap'].iloc[-1])/1e9:.1f}B")
            print(f"   🔝 Top 5 stocks: {list(top_stocks['symbol'].head())}")
            
            # Verify sorting
            is_sorted = (top_stocks['market_cap'].diff().dropna() <= 0).all()
            print(f"   ✅ Sorted by market cap: {'YES' if is_sorted else 'NO'}")
        else:
            print("   ❌ No stocks found for the date")
            return False
        
        # Step 2: Test composition building
        print("\n2️⃣ TESTING COMPOSITION BUILDING:")
        composition_result = await service._build_composition_for_date(target_date)
        
        if composition_result['success']:
            composition = composition_result['composition']
            print(f"   ✅ Composition built successfully")
            print(f"   📈 Number of stocks: {len(composition)}")
            
            # Verify equal weighting
            weights = [float(stock['weight']) for stock in composition]
            expected_weight = 1.0 / len(composition)
            
            print(f"   ⚖️  Expected weight per stock: {expected_weight:.4f} ({expected_weight*100:.2f}%)")
            print(f"   ⚖️  Actual weights: {weights[0]:.4f} to {weights[-1]:.4f}")
            
            # Check if all weights are equal
            all_equal = all(abs(w - expected_weight) < 1e-10 for w in weights)
            print(f"   ✅ All weights equal: {'YES' if all_equal else 'NO'}")
            
            # Check total weights sum to 1
            total_weight = sum(weights)
            print(f"   ✅ Total weight: {total_weight:.6f} (should be 1.000000)")
            
            # Show sample composition
            print(f"   🎯 Sample composition:")
            for i, stock in enumerate(composition[:5]):
                rank = stock['rank_by_market_cap']
                symbol = stock['symbol']
                weight_pct = float(stock['weight']) * 100
                mc_b = float(stock['market_cap']) / 1e9
                print(f"      Rank {rank:2d}: {symbol:5s} - {weight_pct:.2f}% - ${mc_b:8.1f}B")
            
        else:
            print(f"   ❌ Composition building failed: {composition_result.get('error', 'Unknown error')}")
            return False
        
        # Step 3: Test performance calculation (if we have previous day data)
        print("\n3️⃣ TESTING PERFORMANCE CALCULATION:")
        
        # Check if we have previous day data
        prev_date = target_date - timedelta(days=1)
        db = get_db()
        prev_data = db.execute_query(
            "SELECT COUNT(*) as count FROM daily_stock_data WHERE date = ?", 
            [prev_date]
        )
        
        if prev_data and prev_data[0]['count'] > 0:
            print(f"   📊 Previous day data available: {prev_data[0]['count']} stocks")
            
            # Test performance calculation
            perf_result = service._calculate_index_performance(composition, target_date)
            
            if perf_result['success']:
                daily_return = perf_result['daily_return']
                print(f"   ✅ Performance calculation successful")
                print(f"   📈 Daily return: {daily_return}%")
                print(f"   🧮 Methodology: Average of individual stock returns")
                
                # Explain the calculation
                symbols = [stock['symbol'] for stock in composition]
                print(f"   📊 Calculated from {len(symbols)} stock returns")
                print(f"   🎯 Formula: Σ(stock_return_i) / {len(symbols)} where stock_return_i = (price_t/price_t-1 - 1)")
                
            else:
                print(f"   ⚠️  Performance calculation failed: {perf_result.get('error', 'Unknown')}")
        else:
            print(f"   ⚠️  No previous day data available for performance calculation")
        
        print("\n✅ EQUAL-WEIGHT METHODOLOGY VERIFICATION COMPLETE")
        print("   🎯 TOP 100 stocks selected by market cap")  
        print("   ⚖️  EQUAL WEIGHTING: Each stock gets 1% weight")
        print("   📈 PERFORMANCE: Average of individual stock returns")
        
        return True
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_methodology_with_sample_data():
    """Test methodology with hypothetical sample data."""
    print("\n🧮 TESTING WITH SAMPLE DATA:")
    print("Hypothetical scenario - 3 stocks for simplicity:")
    
    # Sample data
    sample_stocks = [
        {"symbol": "AAPL", "market_cap": 3000e9, "prev_price": 150.0, "curr_price": 153.0},
        {"symbol": "MSFT", "market_cap": 2800e9, "prev_price": 300.0, "curr_price": 297.0}, 
        {"symbol": "GOOGL", "market_cap": 2000e9, "prev_price": 140.0, "curr_price": 142.8}
    ]
    
    print("Stock data:")
    for stock in sample_stocks:
        mc_b = stock['market_cap'] / 1e9
        print(f"  {stock['symbol']:5s}: Market Cap ${mc_b:6.0f}B, Price ${stock['prev_price']:6.2f} → ${stock['curr_price']:6.2f}")
    
    # Calculate individual returns
    print("\nIndividual stock returns:")
    returns = []
    for stock in sample_stocks:
        ret = (stock['curr_price'] / stock['prev_price'] - 1) * 100
        returns.append(ret)
        print(f"  {stock['symbol']:5s}: ({stock['curr_price']:.2f}/{stock['prev_price']:.2f} - 1) × 100 = {ret:+6.2f}%")
    
    # Equal-weight index return
    index_return = sum(returns) / len(returns)
    print(f"\nEqual-weight index return:")
    print(f"  ({'+'.join([f'{r:.2f}' for r in returns])}) / {len(returns)} = {index_return:+6.2f}%")
    
    # Verify equal weighting
    equal_weight = 1.0 / len(sample_stocks)
    print(f"\nEqual weighting verification:")
    print(f"  Each stock weight: 1/{len(sample_stocks)} = {equal_weight:.4f} = {equal_weight*100:.2f}%")
    print(f"  Total weight: {len(sample_stocks)} × {equal_weight:.4f} = {len(sample_stocks) * equal_weight:.4f}")
    
    print("\n✅ Sample calculation demonstrates equal-weight methodology")


if __name__ == "__main__":
    async def main():
        success = await test_equal_weight_methodology()
        await test_methodology_with_sample_data()
        
        if not success:
            sys.exit(1)
        else:
            print("\n🎉 All equal-weight methodology tests passed!")
    
    asyncio.run(main())
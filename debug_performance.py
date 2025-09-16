#!/usr/bin/env python3
"""
Debug performance calculation to find the units issue.
"""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    """Debug performance calculation."""
    db = get_db()
    
    print("🔍 DEBUGGING PERFORMANCE CALCULATION")
    print("=" * 50)
    
    # Test the exact SQL query from the performance calculation
    test_date = '2025-01-16'
    
    # Get the 100 symbols from the composition 
    symbols_result = db.execute_query(f"SELECT symbol FROM index_compositions WHERE date = '{test_date}' ORDER BY rank_by_market_cap")
    if not symbols_result:
        print("❌ No composition data found")
        return
    
    symbols = [row['symbol'] for row in symbols_result]
    symbols_str = "', '".join(symbols[:5])  # Just test first 5 for debugging
    
    print(f"Testing with first 5 symbols: {symbols[:5]}")
    
    # Run the actual performance calculation query
    debug_query = f"""
    WITH 
    -- Get previous day's closing prices for the same symbols
    prev_day AS (
        SELECT d1.symbol, d1.close_price as prev_close
        FROM daily_stock_data d1
        WHERE d1.symbol IN ('{symbols_str}')
          AND d1.date = (
            SELECT MAX(d2.date) 
            FROM daily_stock_data d2 
            WHERE d2.date < '{test_date}'
              AND d2.symbol = d1.symbol
          )
    ),
    -- Get current day's closing prices
    current_day AS (
        SELECT d.symbol, d.close_price as current_close
        FROM daily_stock_data d
        WHERE d.symbol IN ('{symbols_str}')
          AND d.date = '{test_date}'
    ),
    -- Calculate individual stock returns
    stock_returns AS (
        SELECT 
            c.symbol,
            c.current_close,
            p.prev_close,
            ((c.current_close / p.prev_close) - 1) as stock_return_decimal,
            ((c.current_close / p.prev_close) - 1) * 100 as stock_return_percent
        FROM current_day c
        JOIN prev_day p ON c.symbol = p.symbol
        WHERE p.prev_close > 0 AND c.current_close > 0
    )
    SELECT 
        symbol,
        current_close,
        prev_close,
        stock_return_decimal,
        stock_return_percent,
        AVG(stock_return_percent) OVER() as avg_return_percent
    FROM stock_returns
    ORDER BY symbol
    """
    
    result = db.execute_query(debug_query)
    
    if result:
        print("\nStock-level returns (first 5 symbols):")
        print("Symbol | Current | Previous | Return (decimal) | Return (%) | Avg (%)")
        print("-" * 75)
        
        for row in result:
            print(f"{row['symbol']:6} | {row['current_close']:7.2f} | {row['prev_close']:8.2f} | {row['stock_return_decimal']:12.6f} | {row['stock_return_percent']:8.4f} | {row['avg_return_percent']:6.4f}")
        
        avg_return = result[0]['avg_return_percent']
        print(f"\nCalculated average return: {avg_return}")
        print(f"This should match the stored daily_return: 0.00873455")
        print(f"Ratio (calculated/stored): {avg_return / 0.00873455:.2f}")
        
        # Check what the actual performance record shows
        perf_result = db.execute_query(f"SELECT daily_return FROM index_performance WHERE date = '{test_date}'")
        if perf_result:
            stored_return = perf_result[0]['daily_return']
            print(f"\nStored daily_return: {stored_return}")
            print(f"Expected (from calculation): {avg_return}")
            
            if abs(stored_return - avg_return) < 0.0001:
                print("✅ Values match - calculation is storing decimal instead of percent")
                print("🔧 Need to remove the × 100 conversion in query since it's being stored as decimal")
            else:
                print("❌ Values don't match - different issue")
    else:
        print("❌ No calculation results")

if __name__ == "__main__":
    main()
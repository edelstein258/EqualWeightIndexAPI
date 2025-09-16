#!/usr/bin/env python3
"""
Manual verification of performance calculation with all 100 stocks.
"""
import sys
from pathlib import Path
from decimal import Decimal

sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    """Manual verification."""
    db = get_db()
    
    print("🧮 MANUAL PERFORMANCE VERIFICATION")
    print("=" * 50)
    
    test_date = '2025-01-16'
    
    # Get all 100 symbols from composition
    symbols_result = db.execute_query(f"SELECT symbol FROM index_compositions WHERE date = '{test_date}' ORDER BY rank_by_market_cap")
    if not symbols_result:
        print("❌ No composition data found")
        return
    
    symbols = [row['symbol'] for row in symbols_result]
    symbols_str = "', '".join(symbols)
    
    print(f"Calculating returns for all {len(symbols)} stocks...")
    
    # Calculate returns manually using the same logic as the performance calculation
    manual_query = f"""
    WITH 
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
    current_day AS (
        SELECT d.symbol, d.close_price as current_close
        FROM daily_stock_data d
        WHERE d.symbol IN ('{symbols_str}')
          AND d.date = '{test_date}'
    ),
    stock_returns AS (
        SELECT 
            c.symbol,
            ((c.current_close / p.prev_close) - 1) * 100 as stock_return_pct
        FROM current_day c
        JOIN prev_day p ON c.symbol = p.symbol
        WHERE p.prev_close > 0 AND c.current_close > 0
    )
    SELECT 
        AVG(stock_return_pct) as avg_return_pct,
        COUNT(*) as stock_count
    FROM stock_returns
    """
    
    result = db.execute_query(manual_query)
    
    if result:
        manual_avg = result[0]['avg_return_pct']
        stock_count = result[0]['stock_count']
        
        print(f"Manual calculation:")
        print(f"  Stock count with prev prices: {stock_count} (should be 100)")
        print(f"  Average return (manual): {manual_avg}% (in percent units)")
        
        # Get stored performance
        perf_result = db.execute_query(f"SELECT daily_return, cumulative_return FROM index_performance WHERE date = '{test_date}'")
        if perf_result:
            stored_daily = float(perf_result[0]['daily_return'])  # Convert Decimal to float
            stored_cumulative = float(perf_result[0]['cumulative_return'])
            
            print(f"  Stored daily_return: {stored_daily}")
            print(f"  Stored cumulative_return: {stored_cumulative}")
            
            # Check if values match
            manual_avg_float = float(manual_avg)
            
            print(f"\nComparison:")
            print(f"  Manual avg (percent): {manual_avg_float:.6f}")
            print(f"  Stored (units?):     {stored_daily:.6f}")
            
            if abs(manual_avg_float - stored_daily) < 0.0001:
                print("  ✅ MATCH: Stored value is in PERCENT units")
                if abs(stored_daily) < 0.1:
                    print("  📊 Small return makes sense - prices barely changed between days")
            elif abs(manual_avg_float - (stored_daily * 100)) < 0.0001:
                print("  ❌ MISMATCH: Stored value appears to be in DECIMAL units")
                print("  🔧 Need to fix: stored should be percent, not decimal")
            else:
                print("  ❌ UNKNOWN MISMATCH - different issue")
            
            # Check cumulative vs daily relationship
            if stock_count == 100:
                print(f"\n✅ Validation: Exactly 100 stocks with previous prices")
            else:
                print(f"\n❌ Validation FAILED: Only {stock_count} stocks had previous prices")
        
        # Show a few sample calculations for transparency
        print(f"\nSample individual stock returns:")
        sample_query = f"""
        WITH 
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
        current_day AS (
            SELECT d.symbol, d.close_price as current_close
            FROM daily_stock_data d
            WHERE d.symbol IN ('{symbols_str}')
              AND d.date = '{test_date}'
        )
        SELECT 
            c.symbol,
            p.prev_close,
            c.current_close,
            ((c.current_close / p.prev_close) - 1) * 100 as return_pct
        FROM current_day c
        JOIN prev_day p ON c.symbol = p.symbol
        WHERE p.prev_close > 0 AND c.current_close > 0
        ORDER BY ABS(((c.current_close / p.prev_close) - 1) * 100) DESC
        LIMIT 5
        """
        
        sample_result = db.execute_query(sample_query)
        if sample_result:
            print("  Symbol | Prev Price | Curr Price | Return (%)")
            print("  " + "-" * 45)
            for row in sample_result:
                prev_price = float(row['prev_close'])
                curr_price = float(row['current_close'])
                return_pct = float(row['return_pct'])
                print(f"  {row['symbol']:6} | {prev_price:10.2f} | {curr_price:10.2f} | {return_pct:8.4f}")
    
    else:
        print("❌ No manual calculation results")

if __name__ == "__main__":
    main()
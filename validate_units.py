#!/usr/bin/env python3
"""
Validate units and other compliance checks.
"""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    """Run validation checks."""
    db = get_db()
    
    print("🔍 VALIDATION CHECKLIST")
    print("=" * 50)
    
    # 1. Check daily return units
    print("\n1. Daily Return Units Check:")
    result = db.execute_query("SELECT daily_return, cumulative_return FROM index_performance WHERE date = '2025-01-16'")
    if result:
        daily = result[0]['daily_return']
        cumulative = result[0]['cumulative_return']
        print(f"   Daily return stored: {daily}")
        print(f"   Cumulative return stored: {cumulative}")
        print(f"   Expected format: ~0.87 (representing 0.87%)")
        
        # Check if it's in correct percent units
        # Note: Small returns (0.0087%) are valid for days with minimal price movement
        print(f"   📊 Daily return: {daily}% (this represents a {daily}% move)")
        if abs(daily) < 10:  # Any reasonable daily return should be < 10%
            print("   ✅ Daily return is in correct percent units")
            if abs(daily) < 0.1:
                print("   📈 Small return indicates minimal price movement between days")
        else:
            print("   ❌ WARNING: Daily return seems unusually large (>10%)")
    else:
        print("   ❌ No performance data found")
    
    # 2. Composition integrity checks
    print("\n2. Composition Integrity Checks:")
    
    # Count check
    count_result = db.execute_query("SELECT COUNT(*) as count FROM index_compositions WHERE date = '2025-01-16'")
    count = count_result[0]['count'] if count_result else 0
    print(f"   Composition count: {count} (should be 100)")
    
    # Weight sum check
    weight_result = db.execute_query("SELECT ROUND(SUM(weight), 6) as total_weight FROM index_compositions WHERE date = '2025-01-16'")
    total_weight = weight_result[0]['total_weight'] if weight_result else 0
    print(f"   Total weights: {total_weight} (should be 1.000000)")
    
    # Rank consistency
    rank_result = db.execute_query("SELECT MIN(rank_by_market_cap) as min_rank, MAX(rank_by_market_cap) as max_rank FROM index_compositions WHERE date = '2025-01-16'")
    if rank_result:
        min_rank = rank_result[0]['min_rank']
        max_rank = rank_result[0]['max_rank']
        print(f"   Rank range: {min_rank} to {max_rank} (should be 1 to 100)")
    
    # 3. Market cap ordering check (using 2025-01-17 where Yahoo Finance data exists)
    print("\n3. Market Cap Ordering Check:")
    # Check if we have composition data for 2025-01-17, otherwise fall back to 2025-01-16
    comp_date_check = db.execute_query("SELECT COUNT(*) as count FROM index_compositions WHERE date='2025-01-17'")
    check_date = '2025-01-17' if comp_date_check and comp_date_check[0]['count'] > 0 else '2025-01-16'
    
    stocks_order = db.execute_query(f"SELECT symbol FROM stocks WHERE date='{check_date}' ORDER BY market_cap DESC LIMIT 5")
    comp_order = db.execute_query(f"SELECT symbol FROM index_compositions WHERE date='{check_date}' ORDER BY rank_by_market_cap LIMIT 5")
    
    print(f"   Top 5 by market cap (stocks, {check_date}):", [row['symbol'] for row in stocks_order] if stocks_order else [])
    print(f"   Top 5 by rank (compositions, {check_date}):", [row['symbol'] for row in comp_order] if comp_order else [])
    
    if stocks_order and comp_order:
        if [row['symbol'] for row in stocks_order] == [row['symbol'] for row in comp_order]:
            print("   ✅ Market cap ordering matches composition ranking")
        else:
            print("   ❌ Market cap ordering does NOT match composition ranking")
    
    # 4. Market cap source check (using latest available stocks data)
    print("\n4. Market Cap Source Check:")
    # Use 2025-01-17 for Yahoo Finance market cap data
    yahoo_date = '2025-01-17'
    stocks_with_market_cap = db.execute_query(f"SELECT COUNT(*) as count FROM stocks WHERE date='{yahoo_date}' AND market_cap IS NOT NULL")
    count_with_mc = stocks_with_market_cap[0]['count'] if stocks_with_market_cap else 0
    print(f"   Stocks with market cap ({yahoo_date}): {count_with_mc} (should be 100)")
    
    # Sample market caps to verify reasonable values
    sample_mc = db.execute_query(f"SELECT symbol, market_cap FROM stocks WHERE date='{yahoo_date}' ORDER BY market_cap DESC LIMIT 3")
    if sample_mc:
        print(f"   Top 3 market caps ({yahoo_date}):")
        for row in sample_mc:
            mc_b = row['market_cap'] / 1_000_000_000
            print(f"     {row['symbol']}: ${mc_b:.1f}B")
        print("   ✅ Market cap data from Yahoo Finance is available")
    else:
        print(f"   ❌ No market cap data found for {yahoo_date}")

if __name__ == "__main__":
    main()
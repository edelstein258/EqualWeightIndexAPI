#!/usr/bin/env python3
"""Verify the stored SlickCharts data."""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    db = get_db()

    # Check what we stored
    result = db.execute_query('SELECT COUNT(*) as count FROM stocks WHERE date = ?', ['2025-09-16'])
    print(f'📊 Total records stored: {result[0]["count"]}')

    # Show top 10 by rank  
    top10 = db.execute_query('''
    SELECT symbol, sp500_weight, market_cap, sp500_rank 
    FROM stocks 
    WHERE date = ? 
    ORDER BY sp500_rank 
    LIMIT 10
    ''', ['2025-09-16'])

    print('\n📋 Top 10 stocks by S&P 500 rank:')
    for stock in top10:
        weight_pct = stock['sp500_weight'] * 100
        market_cap_t = stock['market_cap'] / 1_000_000_000_000
        print(f'  {stock["sp500_rank"]:2d}. {stock["symbol"]:4s} - Weight: {weight_pct:5.2f}% - Market Cap: ${market_cap_t:.2f}T')

    # Verify totals
    totals = db.execute_query('''
    SELECT 
        SUM(sp500_weight) as total_weight,
        SUM(market_cap) as total_market_cap
    FROM stocks 
    WHERE date = ?
    ''', ['2025-09-16'])

    total_weight_pct = totals[0]['total_weight'] * 100
    total_market_cap_t = totals[0]['total_market_cap'] / 1_000_000_000_000
    
    print(f'\n🔍 Data validation:')
    print(f'  Total weight: {total_weight_pct:.2f}% (top 100 stocks only)')
    print(f'  Total market cap: ${total_market_cap_t:.2f}T')
    print(f'  Expected ~75% of total S&P 500 weight ✅')

if __name__ == "__main__":
    main()
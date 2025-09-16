#!/usr/bin/env python3
"""
Show Yahoo Finance data.
"""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    """Show Yahoo Finance data."""
    db = get_db()
    
    result = db.execute_query('''
        SELECT symbol, company_name, market_cap, sector, industry 
        FROM stocks 
        WHERE date = '2025-01-17' 
        ORDER BY market_cap DESC 
        LIMIT 10
    ''')
    
    print("🏆 Top 10 stocks from Yahoo Finance (2025-01-17):")
    print("-" * 80)
    print(f"{'Symbol':<8} {'Company':<25} {'Market Cap':<12} {'Sector':<20}")
    print("-" * 80)
    
    for row in result:
        mc_t = row['market_cap'] / 1_000_000_000_000
        mc_b = row['market_cap'] / 1_000_000_000
        
        if mc_t >= 1:
            mc_str = f"${mc_t:.2f}T"
        else:
            mc_str = f"${mc_b:.0f}B"
            
        company = (row['company_name'] or row['symbol'])[:24]
        sector = (row['sector'] or 'N/A')[:19]
        
        print(f"{row['symbol']:<8} {company:<25} {mc_str:<12} {sector:<20}")
    
    # Count by data source
    yahoo_count = db.execute_query('SELECT COUNT(*) as count FROM stocks WHERE date = \'2025-01-17\'')[0]['count']
    print(f"\n📊 Total stocks from Yahoo Finance: {yahoo_count}")
    
    # Show sector breakdown
    sectors = db.execute_query('''
        SELECT sector, COUNT(*) as count 
        FROM stocks 
        WHERE date = '2025-01-17' 
        GROUP BY sector 
        ORDER BY count DESC
    ''')
    
    print(f"\n🏭 Sector breakdown:")
    for sector_row in sectors[:8]:  # Top 8 sectors
        sector_name = sector_row['sector'] or 'Unknown'
        print(f"  {sector_name}: {sector_row['count']} companies")

if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""
Simple data verification script.
"""
import sys
from pathlib import Path
import logging

# Configure root logging for this standalone script
# If you still don't see logs, uncomment the two lines that clear pre-existing handlers.
# for h in logging.root.handlers[:]:
#     logging.root.removeHandler(h)
logging.basicConfig(
    level=logging.INFO,  # change to DEBUG if you want even more detail
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

# Optionally, be explicit about the database logger level too:
logging.getLogger("app.core.database").setLevel(logging.INFO)


sys.path.append(str(Path(__file__).parent))

from app.core.database import get_db

def main():
    """Check what data we have."""
    db = get_db()

    tables = db.execute_query("SHOW TABLES")
    print("🏷️  Database tables:")
    for row in tables:
        data = db.execute_query(f"SELECT COUNT(*) as count FROM {row['name']}")
        print(f"  - {row}: {data[0]['count']} records")
    
    # Check stocks table
    stocks_query = "SELECT date, COUNT(*) as count FROM stocks GROUP BY date ORDER BY date DESC LIMIT 10"
    stocks_result = db.execute_query(stocks_query)
    
    print("📊 Stocks data by date:")
    for row in stocks_result:
        print(f"  {row['date']}: {row['count']} stocks")
    
    # Check daily_stock_data table
    daily_query = "SELECT date, COUNT(*) as count FROM daily_stock_data GROUP BY date ORDER BY date DESC LIMIT 10"
    daily_result = db.execute_query(daily_query)

    latest_result = db.execute_query("SELECT * FROM latest_top_100_stocks")
    for row in latest_result:
        print(f"\n🏆 Latest top 100 stocks: {row['date']}, total market cap: ${row['total_market_cap'] / 1_000_000_000:.2f}B")
    
    print("\n📈 Daily stock data by date:")
    for row in daily_result:
        print(f"  {row['date']}: {row['count']} records")
    
    # Show sample stocks for latest date
    if stocks_result:
        latest_date = stocks_result[0]['date']
        sample_query = f"SELECT symbol, company_name, market_cap, sp500_weight FROM stocks WHERE date = '{latest_date}' ORDER BY market_cap DESC LIMIT 5"
        sample_result = db.execute_query(sample_query)
        
        print(f"\n🔝 Top 5 stocks for {latest_date}:")
        for row in sample_result:
            market_cap_b = row['market_cap'] / 1_000_000_000
            weight_pct = row['sp500_weight'] * 100
            print(f"  {row['symbol']}: {row['company_name']} - ${market_cap_b:.1f}B ({weight_pct:.2f}%)")

if __name__ == "__main__":
    main()
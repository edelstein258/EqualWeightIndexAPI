from app.core.database import get_db

def main():
    db = get_db()
    
    # Check what data was stored for 2025-01-17
    print('Data stored for 2025-01-17:')
    stocks_count = db.execute_query('SELECT COUNT(*) as count FROM stocks WHERE date = ?', ['2025-01-17'])
    daily_count = db.execute_query('SELECT COUNT(*) as count FROM daily_stock_data WHERE date = ?', ['2025-01-17'])
    
    print(f'Stocks: {stocks_count[0]["count"] if stocks_count else 0}')
    print(f'Daily data: {daily_count[0]["count"] if daily_count else 0}')
    
    # Check top 10 stocks by market cap
    print('\nTop 10 stocks by market cap for 2025-01-17 (compliant data):')
    top_stocks = db.execute_query('''
        SELECT symbol, company_name, market_cap, sp500_rank 
        FROM stocks 
        WHERE date = ? 
        ORDER BY market_cap DESC 
        LIMIT 10
    ''', ['2025-01-17'])
    
    for stock in top_stocks:
        mc_b = stock['market_cap'] / 1_000_000_000
        print(f'{stock["sp500_rank"]:3d}. {stock["symbol"]:5s} - {stock["company_name"][:30]:30s} ${mc_b:8.1f}B')
    
    # Check that ALL stocks have complete data (no placeholders)
    print('\nData completeness check:')
    incomplete = db.execute_query('''
        SELECT s.symbol, s.market_cap as stock_mc, d.close_price, d.adjusted_close, d.volume
        FROM stocks s
        JOIN daily_stock_data d ON s.symbol = d.symbol AND s.date = d.date
        WHERE s.date = ? 
          AND (s.market_cap IS NULL OR s.market_cap <= 0 
               OR d.close_price IS NULL OR d.close_price <= 0
               OR d.adjusted_close IS NULL OR d.adjusted_close <= 0
               OR d.volume IS NULL OR d.volume <= 0)
    ''', ['2025-01-17'])
    
    print(f'Stocks with incomplete/placeholder data: {len(incomplete)}')
    if incomplete:
        print('Incomplete stocks found (THIS SHOULD BE EMPTY):')
        for stock in incomplete:
            print(f'  {stock["symbol"]}: mc={stock["stock_mc"]}, close={stock["close_price"]}, adj_close={stock["adjusted_close"]}, vol={stock["volume"]}')
    else:
        print('✅ ALL stocks have complete, validated data - no placeholders found')

if __name__ == "__main__":
    main()
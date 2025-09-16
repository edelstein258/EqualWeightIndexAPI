from app.core.database import get_db

def main():
    db = get_db()
    
    print("=== INDEX COMPOSITION DATA ===")
    comp_dates = db.execute_query('SELECT DISTINCT date FROM index_compositions ORDER BY date')
    if comp_dates:
        print(f"Composition dates: {[row['date'] for row in comp_dates]}")
        
        # Check composition for 2025-01-17
        comp_2017 = db.execute_query('SELECT COUNT(*) as count FROM index_compositions WHERE date = ?', ['2025-01-17'])
        if comp_2017:
            print(f"Index composition 2025-01-17: {comp_2017[0]['count']} stocks")
    else:
        print("No composition data found")
    
    print("\n=== INDEX PERFORMANCE DATA ===")
    perf_dates = db.execute_query('SELECT date, daily_return, cumulative_return FROM index_performance ORDER BY date')
    if perf_dates:
        print("Performance data:")
        for row in perf_dates:
            print(f"  {row['date']}: daily={row['daily_return']}%, cumulative={row['cumulative_return']}%")
    else:
        print("No performance data found")
    
    print("\n=== DATA AVAILABILITY FOR INDEX BUILDING ===")
    # Check if we have both current and previous day data for building
    dates_with_data = db.execute_query('''
        SELECT 
            date,
            COUNT(*) as stock_count,
            AVG(market_cap)/1000000000 as avg_market_cap_b
        FROM stocks 
        WHERE date IN ('2025-01-16', '2025-01-17')
        GROUP BY date 
        ORDER BY date
    ''')
    
    for row in dates_with_data:
        print(f"  {row['date']}: {row['stock_count']} stocks, avg market cap ${row['avg_market_cap_b']:.1f}B")

if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""
Quick script to inspect DuckDB database tables and data.
Shows table structure, row counts, and sample data.
"""

import sys
from pathlib import Path
import duckdb

# Add the app directory to path
sys.path.append(str(Path(__file__).parent))

from app.core.config import get_settings
from app.core.database import get_db

def inspect_database():
    """Inspect the DuckDB database and print table information."""
    print("=" * 60)
    print("DUCKDB DATABASE INSPECTION")
    print("=" * 60)
    
    try:
        # Get database connection
        settings = get_settings()
        db = get_db()
        
        print(f"Database path: {settings.database_path}")
        print(f"Database exists: {settings.database_path.exists()}")
        print()
        
        # Get all tables
        tables_query = """
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'main' 
        ORDER BY table_name
        """
        
        tables = db.execute_query(tables_query)
        print(f"Found {len(tables)} tables:")
        print("-" * 40)
        
        for table in tables:
            table_name = table['table_name']
            print(f"\n📊 TABLE: {table_name}")
            
            # Get table schema
            try:
                schema = db.execute_query(f"DESCRIBE {table_name}")
                print("   Columns:")
                for col in schema:
                    print(f"     - {col['column_name']}: {col['column_type']}")
                
                # Get row count
                count = db.execute_query(f"SELECT COUNT(*) as count FROM {table_name}")
                row_count = count[0]['count']
                print(f"   Row count: {row_count:,}")
                
                # Show sample data if table has rows
                if row_count > 0:
                    print("   Sample data (first 3 rows):")
                    sample = db.execute_query(f"SELECT * FROM {table_name} LIMIT 3")
                    for i, row in enumerate(sample, 1):
                        print(f"     Row {i}: {dict(row)}")
                
                print()
                
            except Exception as e:
                print(f"   ❌ Error inspecting table: {e}")
        
        # Show database file size if it exists
        if settings.database_path.exists():
            size_mb = settings.database_path.stat().st_size / (1024 * 1024)
            print(f"Database file size: {size_mb:.2f} MB")
        
    except Exception as e:
        print(f"❌ Error inspecting database: {e}")
        import traceback
        traceback.print_exc()

def quick_data_check():
    """Quick check of data quality and recent entries."""
    print("\n" + "=" * 60)
    print("QUICK DATA QUALITY CHECK")
    print("=" * 60)
    
    try:
        db = get_db()
        
        # Check daily_stock_data
        print("\n🔍 Daily Stock Data:")
        daily_check = db.execute_query("""
            SELECT 
                COUNT(*) as total_records,
                COUNT(DISTINCT symbol) as unique_symbols,
                MIN(date) as earliest_date,
                MAX(date) as latest_date
            FROM daily_stock_data
        """)
        
        if daily_check:
            data = daily_check[0]
            print(f"   Total records: {data['total_records']:,}")
            print(f"   Unique symbols: {data['unique_symbols']:,}")
            print(f"   Date range: {data['earliest_date']} to {data['latest_date']}")
        
        # Check stocks metadata
        print("\n🔍 Stocks Metadata:")
        stocks_check = db.execute_query("""
            SELECT 
                COUNT(*) as total_records,
                COUNT(DISTINCT symbol) as unique_symbols,
                MIN(date) as earliest_date,
                MAX(date) as latest_date,
                COUNT(*) FILTER (WHERE market_cap IS NOT NULL) as with_market_cap
            FROM stocks
        """)
        
        if stocks_check:
            data = stocks_check[0]
            print(f"   Total records: {data['total_records']:,}")
            print(f"   Unique symbols: {data['unique_symbols']:,}")
            print(f"   Date range: {data['earliest_date']} to {data['latest_date']}")
            print(f"   Records with market cap: {data['with_market_cap']:,}")
        
        # Check index compositions
        print("\n🔍 Index Compositions:")
        index_check = db.execute_query("""
            SELECT 
                COUNT(*) as total_records,
                COUNT(DISTINCT symbol) as unique_symbols,
                MIN(date) as earliest_date,
                MAX(date) as latest_date
            FROM index_compositions
        """)
        
        if index_check:
            data = index_check[0]
            print(f"   Total records: {data['total_records']:,}")
            print(f"   Unique symbols: {data['unique_symbols']:,}")
            print(f"   Date range: {data['earliest_date']} to {data['latest_date']}")
        
        # Show recent data samples
        print("\n🔍 Recent Daily Stock Data (last 5 records):")
        recent = db.execute_query("""
            SELECT symbol, date, close_price, volume 
            FROM daily_stock_data 
            ORDER BY date DESC, symbol 
            LIMIT 5
        """)
        
        for record in recent:
            print(f"   {record['symbol']} - {record['date']}: ${record['close_price']} (vol: {record['volume']:,})")
        
    except Exception as e:
        print(f"❌ Error in data quality check: {e}")

if __name__ == "__main__":
    inspect_database()
    quick_data_check()
    print("\n" + "=" * 60)
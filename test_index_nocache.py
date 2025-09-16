#!/usr/bin/env python3
"""
Test index construction with no external cache dependency.
"""
import sys
import asyncio
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.services.index_service import IndexConstructionService
from app.core.database import get_db

class SimpleCache:
    """Simple in-memory cache for testing."""
    def __init__(self):
        self._data = {}
    
    def get(self, key):
        return self._data.get(key)
    
    def set(self, key, value, ttl=None):
        self._data[key] = value
    
    def delete_pattern(self, pattern):
        # Simple implementation - delete all keys
        self._data.clear()
        return len(self._data)
    
    def flush_all(self):
        self._data.clear()

async def main():
    """Test index construction with simple cache."""
    db = get_db()
    cache = SimpleCache()
    service = IndexConstructionService(db=db, cache=cache)
    
    test_date = date(2025, 1, 16)
    print(f"🧪 Testing index construction for {test_date} (no Redis)")
    
    try:
        # Clear any existing data for this date first
        db.execute_query("DELETE FROM index_compositions WHERE date = ?", [test_date.isoformat()])
        db.execute_query("DELETE FROM index_performance WHERE date = ?", [test_date.isoformat()])
        db.execute_query("DELETE FROM composition_changes WHERE date = ?", [test_date.isoformat()])
        
        result = await service.build_index_for_date_range(test_date, test_date)
        
        print("📊 Result:")
        for key, value in result.items():
            print(f"  {key}: {value}")
        
        # Check what was created
        comp_query = "SELECT COUNT(*) as count FROM index_compositions WHERE date = ?"
        comp_result = db.execute_query(comp_query, [test_date.isoformat()])
        print(f"\n📈 Index compositions created: {comp_result[0]['count']}")
        
        perf_query = "SELECT * FROM index_performance WHERE date = ?"
        perf_result = db.execute_query(perf_query, [test_date.isoformat()])
        print(f"📈 Performance records created: {len(perf_result)}")
        
        if perf_result:
            perf = perf_result[0]
            print(f"🎯 Performance: daily={perf.get('daily_return')}, cumulative={perf.get('cumulative_return')}")
        else:
            print("❌ No performance records created - checking why...")
            
            # Check if we have the required data
            stocks_query = "SELECT COUNT(*) as count FROM stocks WHERE date = ?"
            stocks_result = db.execute_query(stocks_query, [test_date.isoformat()])
            print(f"   Stocks available: {stocks_result[0]['count']}")
            
            daily_query = "SELECT COUNT(*) as count FROM daily_stock_data WHERE date = ?"
            daily_result = db.execute_query(daily_query, [test_date.isoformat()])
            print(f"   Daily data available: {daily_result[0]['count']}")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
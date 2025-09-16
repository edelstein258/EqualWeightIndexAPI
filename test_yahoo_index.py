#!/usr/bin/env python3
"""
Test index construction with Yahoo Finance data.
"""
import sys
import asyncio
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.services.index_service import IndexConstructionService
from app.core.database import get_db

class SimpleCache:
    def __init__(self):
        self._data = {}
    def get(self, key):
        return self._data.get(key)
    def set(self, key, value, ttl=None):
        self._data[key] = value
    def delete_pattern(self, pattern):
        self._data.clear()
        return len(self._data)
    def flush_all(self):
        self._data.clear()

async def main():
    """Test with Yahoo Finance data."""
    db = get_db()
    cache = SimpleCache()
    service = IndexConstructionService(db=db, cache=cache)
    
    test_date = date(2025, 1, 17)
    print(f"🧪 Testing index construction for {test_date} (Yahoo Finance data)")
    
    try:
        # Clear existing data
        db.execute_query("DELETE FROM index_compositions WHERE date = ?", [test_date.isoformat()])
        db.execute_query("DELETE FROM index_performance WHERE date = ?", [test_date.isoformat()])
        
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
            daily = float(perf.get('daily_return', 0))
            cumulative = float(perf.get('cumulative_return', 0))
            print(f"🎯 Performance: daily={daily:.6f}%, cumulative={cumulative:.6f}%")
            
            # Show top 5 stocks in this index
            top_stocks = db.execute_query(f"""
                SELECT ic.symbol, s.company_name, ic.market_cap, ic.rank_by_market_cap
                FROM index_compositions ic
                JOIN stocks s ON ic.symbol = s.symbol AND ic.date = s.date
                WHERE ic.date = '{test_date.isoformat()}'
                ORDER BY ic.rank_by_market_cap
                LIMIT 5
            """)
            
            print(f"\n🔝 Top 5 stocks in index:")
            for stock in top_stocks:
                mc_t = stock['market_cap'] / 1_000_000_000_000
                company = stock['company_name'] or stock['symbol']
                print(f"  #{stock['rank_by_market_cap']}: {stock['symbol']} ({company[:30]}) - ${mc_t:.2f}T")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
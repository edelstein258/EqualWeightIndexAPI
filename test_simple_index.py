#!/usr/bin/env python3
"""
Simple index construction test.
"""
import sys
import asyncio
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from app.services.index_service import IndexConstructionService
from app.core.database import get_db

async def main():
    """Test index construction."""
    db = get_db()
    service = IndexConstructionService(db=db)
    
    test_date = date(2025, 1, 16)
    print(f"🧪 Testing index construction for {test_date}")
    
    try:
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
        
    except Exception as e:
        print(f"❌ Error: {e}")
        raise

if __name__ == "__main__":
    asyncio.run(main())
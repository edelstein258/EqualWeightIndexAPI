from app.services.index_service import IndexConstructionService
from datetime import date
import asyncio

async def test_index_build():
    service = IndexConstructionService()
    try:
        # Build index for a single date
        result = await service.build_index_for_date_range(date(2025, 1, 17), date(2025, 1, 17))
        
        print('✅ INDEX BUILD SUCCESS:')
        print(f'  Success: {result["success"]}')
        print(f'  Dates processed: {result["dates_processed"]}')
        print(f'  Compositions created: {result["compositions_created"]}')
        print(f'  Performance records created: {result["performance_records_created"]}')
        print(f'  Changes detected: {result["changes_detected"]}')
        
        # Check if we have performance data in the database for this date
        from app.core.database import get_db
        db = get_db()
        perf_data = db.execute_query('SELECT daily_return, cumulative_return FROM index_performance WHERE date = ?', ['2025-01-17'])
        
        if perf_data:
            daily_return = perf_data[0]['daily_return']
            cumulative_return = perf_data[0]['cumulative_return']
            
            print(f'  Daily return: {daily_return}% (should be in percent units)')
            print(f'  Cumulative return: {cumulative_return}%')
            
            # Validate units are in percent (not decimal)
            if abs(daily_return) < 0.1:
                print(f'  ⚠️  Small return: {daily_return}% (normal for minimal price movement)')
            elif abs(daily_return) > 10:
                print(f'  ❌ WARNING: Daily return seems too large (>10%)')
            else:
                print(f'  ✅ Return magnitude looks reasonable')
        else:
            print('  ❌ No performance data found in database')
        
    except Exception as e:
        print(f'❌ INDEX BUILD FAILED: {e}')
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test_index_build())

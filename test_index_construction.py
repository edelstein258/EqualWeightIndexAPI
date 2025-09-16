#!/usr/bin/env python3
"""
Test script to verify index construction with updated date-wise stocks metadata schema
"""
import sys
from pathlib import Path
sys.path.append(str(Path('.').absolute()))

from datetime import date
from app.services.index_service import IndexConstructionService
from app.core.database import get_db
import asyncio

async def test_index_construction():
    print("🏗️  TESTING INDEX CONSTRUCTION")
    print("=" * 50)
    
    # Initialize service
    index_service = IndexConstructionService()
    
    # Test with a recent date that should have data
    test_date = date(2025, 9, 12)
    
    print(f"\n📅 Testing index construction for: {test_date}")
    
    # Clean up any existing data for this date to avoid conflicts
    db = get_db()
    db.execute_query(f"DELETE FROM index_compositions WHERE date = '{test_date.isoformat()}'")
    db.execute_query(f"DELETE FROM index_performance WHERE date = '{test_date.isoformat()}'")
    print("✅ Cleaned up existing test data")
    
    try:
        # Test getting top stocks for the date
        print("🔍 Step 1: Getting top stocks for date...")
        top_stocks = index_service._get_top_stocks_for_date(test_date)
        
        if top_stocks.empty:
            print("❌ No stocks found for the date")
            return False
        
        print(f"✅ Found {len(top_stocks)} stocks")
        print("   Top 5 stocks:")
        for i, row in top_stocks.head(5).iterrows():
            symbol = row['symbol']
            market_cap = float(row['market_cap']) / 1e9
            rank = int(row['sp500_rank'])
            price = float(row['close_price'])
            print(f"     {rank:2d}. {symbol:5s} - ${market_cap:6.1f}B (${price:.2f})")
        
        # Test building composition for the date
        print(f"\n🏗️  Step 2: Building composition for {test_date}...")
        composition_result = await index_service._build_composition_for_date(test_date)
        
        if not composition_result['success']:
            print(f"❌ Failed to build composition: {composition_result.get('error')}")
            return False
        
        composition = composition_result['composition']
        total_value = composition_result['total_notional_value']
        
        print(f"✅ Successfully built composition with {len(composition)} stocks")
        print(f"   Total notional value: ${total_value:,.2f}")
        
        # Show sample composition
        print("   Sample composition (first 5 stocks):")
        for i, stock in enumerate(composition[:5]):
            symbol = stock['symbol']
            rank = stock['rank_by_market_cap']
            market_cap = float(stock['market_cap']) / 1e9
            price = float(stock['price'])
            shares = float(stock['shares_in_index'])
            notional = float(stock['notional_value'])
            print(f"     {rank:2d}. {symbol:5s} - ${market_cap:5.1f}B @ ${price:6.2f} = {shares:8.2f} shares (${notional:,.2f})")
        
        # Test performance calculation
        print(f"\n📊 Step 3: Testing performance calculation...")
        performance_result = index_service._calculate_index_performance(composition, test_date)
        
        if not performance_result['success']:
            print(f"❌ Failed to calculate performance: {performance_result.get('error')}")
            return False
        
        daily_return = performance_result['daily_return']
        cumulative_return = performance_result['cumulative_return']
        
        print(f"✅ Successfully calculated performance")
        print(f"   Daily return: {daily_return:.4f}%" if daily_return else "   Daily return: N/A (first day)")
        print(f"   Cumulative return: {cumulative_return:.4f}%")
        
        # Check if data was stored in database
        
        composition_count = db.execute_query(f"""
            SELECT COUNT(*) as count 
            FROM index_compositions 
            WHERE date = '{test_date.isoformat()}'
        """)[0]['count']
        
        performance_count = db.execute_query(f"""
            SELECT COUNT(*) as count 
            FROM index_performance 
            WHERE date = '{test_date.isoformat()}'
        """)[0]['count']
        
        print(f"\n💾 Database verification:")
        print(f"   Composition records stored: {composition_count}")
        print(f"   Performance records stored: {performance_count}")
        
        if composition_count > 0 and performance_count > 0:
            print("\n🎉 INDEX CONSTRUCTION TEST: PASSED!")
            return True
        else:
            print("\n❌ INDEX CONSTRUCTION TEST: FAILED - Data not properly stored")
            return False
            
    except Exception as e:
        print(f"\n❌ INDEX CONSTRUCTION TEST: FAILED - {str(e)}")
        import traceback
        traceback.print_exc()
        return False

async def main():
    success = await test_index_construction()
    if success:
        print("\n✅ All tests passed! Index construction is working correctly.")
    else:
        print("\n❌ Tests failed! Check the errors above.")

if __name__ == "__main__":
    asyncio.run(main())
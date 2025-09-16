#!/usr/bin/env python3
"""
Test the hard-fail guard rails by simulating various failure conditions.
"""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent))

from unittest.mock import patch, MagicMock
from datetime import date
import requests
import pandas as pd

# Mock the database and config dependencies  
class MockDB:
    def bulk_insert_df(self, table_name, df, if_exists='append'):
        return len(df)
    def execute_query(self, query, params=None):
        return []

class MockSettings:
    pass

def mock_get_db():
    return MockDB()

def mock_get_settings():
    return MockSettings()

# Patch the imports
with patch('scripts.slickcharts_acquisition.get_db', mock_get_db):
    with patch('scripts.slickcharts_acquisition.get_settings', mock_get_settings):
        from scripts.slickcharts_acquisition import DataAcquisitionService

def test_slickcharts_unavailable():
    """Test hard failure when SlickCharts is unavailable."""
    print("🔒 Testing SlickCharts unavailable scenario...")
    
    service = DataAcquisitionService()
    target_date = date(2025, 9, 16)
    
    # Mock network failure
    with patch('requests.get') as mock_get:
        mock_get.side_effect = requests.exceptions.ConnectionError("Connection failed")
        
        try:
            result = service.acquire_data_for_date(target_date)
            print("❌ FAIL: Should have raised exception")
            return False
        except Exception as e:
            if "SlickCharts unavailable" in str(e):
                print("✅ PASS: Hard failure on SlickCharts unavailable")
                return True
            else:
                print(f"❌ FAIL: Wrong exception: {e}")
                return False

def test_insufficient_data():
    """Test hard failure when insufficient data."""
    print("\n📊 Testing insufficient data scenario...")
    
    service = DataAcquisitionService()
    target_date = date(2025, 9, 16)
    
    # Mock response with only 50 stocks
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = "<table></table>"
    
    with patch('requests.get', return_value=mock_response):
        with patch('pandas.read_html') as mock_read_html:
            # Only 50 stocks (insufficient)
            mock_df = pd.DataFrame({
                'Symbol': [f'STOCK{i}' for i in range(50)],
                'Weight': [f'{1.0/50:.4f}%' for _ in range(50)],
                'Price': [100.0 + i for i in range(50)]
            })
            mock_read_html.return_value = [mock_df]
            
            try:
                result = service.acquire_data_for_date(target_date)
                print("❌ FAIL: Should have raised exception for insufficient data")
                return False
            except ValueError as e:
                if "Insufficient" in str(e) or "100" in str(e):
                    print("✅ PASS: Hard failure on insufficient data")
                    return True
                else:
                    print(f"❌ FAIL: Wrong exception: {e}")
                    return False

def test_malformed_data():
    """Test hard failure when data is malformed."""
    print("\n🔧 Testing malformed data scenario...")
    
    service = DataAcquisitionService()
    target_date = date(2025, 9, 16)
    
    # Mock response with malformed HTML
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = "Not a table"
    
    with patch('requests.get', return_value=mock_response):
        with patch('pandas.read_html', side_effect=ValueError("No tables found")):
            
            try:
                result = service.acquire_data_for_date(target_date)
                print("❌ FAIL: Should have raised exception for malformed data")
                return False
            except ValueError as e:
                if "No tables found" in str(e):
                    print("✅ PASS: Hard failure on malformed data")
                    return True
                else:
                    print(f"❌ FAIL: Wrong exception: {e}")
                    return False

def test_missing_weight_column():
    """Test hard failure when Weight column is missing."""
    print("\n📋 Testing missing weight column scenario...")
    
    service = DataAcquisitionService()
    target_date = date(2025, 9, 16)
    
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = "<table></table>"
    
    with patch('requests.get', return_value=mock_response):
        with patch('pandas.read_html') as mock_read_html:
            # Missing Weight column
            mock_df = pd.DataFrame({
                'Symbol': [f'STOCK{i}' for i in range(100)],
                'Price': [100.0 + i for i in range(100)]
                # No 'Weight' column!
            })
            mock_read_html.return_value = [mock_df]
            
            try:
                result = service.acquire_data_for_date(target_date)
                print("❌ FAIL: Should have raised exception for missing Weight column")
                return False
            except ValueError as e:
                if "missing required columns" in str(e).lower() and "weight" in str(e).lower():
                    print("✅ PASS: Hard failure on missing Weight column")
                    return True
                else:
                    print(f"❌ FAIL: Wrong exception: {e}")
                    return False

def main():
    print("🛡️  Testing Hard-Fail Guard Rails")
    print("=" * 50)
    
    tests = [
        test_slickcharts_unavailable,
        test_insufficient_data, 
        test_malformed_data,
        test_missing_weight_column
    ]
    
    results = []
    for test in tests:
        try:
            results.append(test())
        except Exception as e:
            print(f"❌ Test failed with exception: {e}")
            results.append(False)
    
    print("\n" + "=" * 50)
    print("📋 STAGE 2.5 RESULTS:")
    
    test_names = [
        "SlickCharts unavailable",
        "Insufficient data", 
        "Malformed data",
        "Missing Weight column"
    ]
    
    for name, result in zip(test_names, results):
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {name}: {status}")
    
    all_passed = all(results)
    if all_passed:
        print("\n🎉 All guard rails working correctly!")
    else:
        print("\n⚠️  Some guard rails need attention")
    
    return all_passed

if __name__ == "__main__":
    main()
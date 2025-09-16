#!/usr/bin/env python3
"""
Simple test for SlickCharts acquisition logic without database dependencies.
Tests the core parsing and validation logic.
"""
import pytest
from unittest.mock import patch, MagicMock
from datetime import date
import pandas as pd
import sys
from pathlib import Path

# Add the scripts directory to path
sys.path.append(str(Path(__file__).parent))

# Mock the database and config dependencies
class MockDB:
    def bulk_insert_df(self, table_name, df, if_exists='append'):
        # Validate that we're getting the right columns for the stocks table
        if table_name == 'stocks':
            expected_columns = {
                'symbol', 'date', 'company_name', 'sector', 'industry', 
                'market_cap', 'shares_outstanding', 'sp500_weight', 'sp500_rank', 
                'country', 'created_at'
            }
            actual_columns = set(df.columns)
            if not expected_columns.issubset(actual_columns):
                missing = expected_columns - actual_columns
                raise ValueError(f"Missing required columns for stocks table: {missing}")
        return len(df)
    
    def execute_query(self, query, params=None):
        return []

class MockSettings:
    pass

def mock_get_db():
    return MockDB()

def mock_get_settings():
    return MockSettings()

# Patch the imports before importing the main module
with patch('scripts.slickcharts_acquisition.get_db', mock_get_db):
    with patch('scripts.slickcharts_acquisition.get_settings', mock_get_settings):
        from scripts.slickcharts_acquisition import DataAcquisitionService


class TestSlickChartsLogic:
    """Test the core SlickCharts logic without database dependencies."""
    
    def test_validate_slickcharts_data_success(self):
        """Test successful data validation with proper SlickCharts format."""
        service = DataAcquisitionService()
        
        # Mock data that matches SlickCharts format - realistic weights that sum to 100%
        symbols = ['AAPL', 'MSFT', 'GOOGL'] + [f'STOCK{i}' for i in range(4, 101)]
        weights = ['7.12%', '6.89%', '4.22%'] + [f'{(1.0/97):.4f}%' for _ in range(97)]  # Ensure same length
        prices = [175.25, 420.50, 145.75] + [100.0 + i for i in range(97)]
        
        mock_data = pd.DataFrame({
            'Symbol': symbols,
            'Weight': weights,
            'Price': prices
        })
        
        validated_data = service._validate_slickcharts_data(mock_data)
        
        # Should have exactly 100 rows
        assert len(validated_data) == 100
        
        # Weights should be converted to decimals
        assert all(isinstance(w, float) and 0 < w < 1 for w in validated_data['Weight'])
        
        # Should have AAPL as first (highest weight)
        assert validated_data.iloc[0]['Symbol'] == 'AAPL'
        assert validated_data.iloc[0]['Weight'] == 0.0712  # 7.12% as decimal
    
    def test_validate_insufficient_data_fails(self):
        """Test that insufficient data (< 100 symbols) fails validation."""
        service = DataAcquisitionService()
        
        # Only 50 symbols
        mock_data = pd.DataFrame({
            'Symbol': [f'STOCK{i}' for i in range(50)],
            'Weight': [f'{i/100:.2f}%' for i in range(50)],
            'Price': [100.0 + i for i in range(50)]
        })
        
        with pytest.raises(ValueError) as exc_info:
            service._validate_slickcharts_data(mock_data)
        
        assert "Insufficient" in str(exc_info.value)
        assert "100" in str(exc_info.value)
    
    def test_validate_missing_columns_fails(self):
        """Test that missing required columns fails validation."""
        service = DataAcquisitionService()
        
        # Missing Weight column
        mock_data = pd.DataFrame({
            'Symbol': [f'STOCK{i}' for i in range(100)],
            'Price': [100.0 + i for i in range(100)]
            # Missing 'Weight' column
        })
        
        with pytest.raises(ValueError) as exc_info:
            service._validate_slickcharts_data(mock_data)
        
        error_msg = str(exc_info.value).lower()
        assert "missing required columns" in error_msg
        assert "weight" in error_msg
    
    def test_calculate_market_caps_from_weights(self):
        """Test market cap calculation from weights."""
        service = DataAcquisitionService()
        
        # Mock validated data
        mock_data = pd.DataFrame({
            'Symbol': ['AAPL', 'MSFT'],
            'Weight': [0.0712, 0.0689],  # 7.12% and 6.89%
            'Price': [175.25, 420.50]
        })
        
        enriched_data = service._calculate_market_caps_from_weights(mock_data)
        
        # Check market cap calculations
        expected_aapl_market_cap = 0.0712 * service.sp500_total_market_cap
        expected_msft_market_cap = 0.0689 * service.sp500_total_market_cap
        
        assert enriched_data.iloc[0]['market_cap'] == int(expected_aapl_market_cap)
        assert enriched_data.iloc[1]['market_cap'] == int(expected_msft_market_cap)
        
        # AAPL should have higher market cap than MSFT
        assert enriched_data.iloc[0]['market_cap'] > enriched_data.iloc[1]['market_cap']
    
    def test_fetch_slickcharts_data_network_failure(self):
        """Test that network failures raise appropriate exceptions."""
        service = DataAcquisitionService()
        
        with patch('requests.get') as mock_get:
            mock_get.side_effect = Exception("Network error")
            
            with pytest.raises(Exception) as exc_info:
                service._fetch_slickcharts_data()
            
            assert "SlickCharts unavailable" in str(exc_info.value)
    
    def test_fetch_slickcharts_data_http_error(self):
        """Test that HTTP errors raise appropriate exceptions."""
        service = DataAcquisitionService()
        
        with patch('requests.get') as mock_get:
            mock_response = MagicMock()
            mock_response.status_code = 404
            mock_get.return_value = mock_response
            
            with pytest.raises(Exception) as exc_info:
                service._fetch_slickcharts_data()
            
            assert "SlickCharts unavailable" in str(exc_info.value)
            assert "HTTP 404" in str(exc_info.value)
    
    def test_acquire_data_integration(self):
        """Test the complete acquisition flow with mocked SlickCharts data."""
        service = DataAcquisitionService()
        target_date = date(2025, 9, 16)
        
        # Mock the SlickCharts fetch to return valid data
        with patch.object(service, '_fetch_slickcharts_data') as mock_fetch:
            mock_data = pd.DataFrame({
                'Symbol': ['AAPL', 'MSFT', 'GOOGL'] + [f'STOCK{i}' for i in range(4, 101)],
                'Weight': ['7.12%', '6.89%', '4.22%'] + [f'{(100-i)/100:.2f}%' for i in range(4, 101)],
                'Price': [175.25, 420.50, 145.75] + [100.0 + i for i in range(4, 101)]
            })
            mock_fetch.return_value = mock_data
            
            # Execute the full acquisition flow
            result = service.acquire_data_for_date(target_date)
        
        # Verify successful completion
        assert result['success'] is True
        assert result['symbols_processed'] == 100
        assert result['date'] == target_date.isoformat()
        assert result['data_source'] == 'slickcharts_only'
    
    def test_database_schema_integration(self):
        """Test that stored data matches the database schema exactly."""
        service = DataAcquisitionService()
        target_date = date(2025, 9, 16)
        
        # Mock data with all required fields
        mock_data = pd.DataFrame({
            'Symbol': ['AAPL', 'MSFT', 'GOOGL'],
            'Weight': [0.0712, 0.0689, 0.0422],  # Already as decimals
            'Price': [175.25, 420.50, 145.75]
        })
        
        enriched_data = service._calculate_market_caps_from_weights(mock_data)
        
        # This should not raise an exception about missing columns
        stored_count = service._store_stock_data(enriched_data, target_date)
        
        # Verify all data was processed
        assert stored_count == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

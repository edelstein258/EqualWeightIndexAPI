"""
Tests for strict SlickCharts data acquisition with guard rails.
Validates that data acquisition fails hard when SlickCharts is unavailable.
"""
import pytest
from unittest.mock import patch, MagicMock
from datetime import date
import pandas as pd
from decimal import Decimal

from scripts.slickcharts_acquisition import DataAcquisitionService


class TestStrictSlickChartsAcquisition:
    """Test strict SlickCharts data acquisition with hard fail guard rails."""
    
    def test_slickcharts_success_populates_market_cap(self, test_db, mock_slickcharts_response):
        """Test successful SlickCharts ingestion populates market cap correctly."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock successful SlickCharts response
        with patch('requests.get', return_value=mock_slickcharts_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock pandas parsing the HTML table
                mock_df = pd.DataFrame({
                    'Symbol': ['AAPL', 'MSFT', 'GOOGL'] + [f'STOCK{i}' for i in range(97)],
                    'Weight': ['7.12%', '6.89%', '4.22%'] + [f'{i/100:.2f}%' for i in range(97, 0, -1)],
                    'Price': [175.25, 420.50, 145.75] + [100.0 + i for i in range(97)]
                })
                mock_read_html.return_value = [mock_df]
                
                # Execute acquisition
                result = service.acquire_data_for_date(target_date)
        
        # Verify success
        assert result['success'] is True
        assert result['symbols_processed'] >= 100
        
        # Verify data in database has SlickCharts market caps
        stocks = test_db.execute_query("SELECT symbol, market_cap FROM stocks WHERE date = ?", {'date': target_date.isoformat()})
        assert len(stocks) >= 100
        
        # Verify market caps are from SlickCharts calculation (weight * total_market_cap)
        for stock in stocks[:3]:  # Check first 3
            assert stock['market_cap'] > 0
            assert isinstance(stock['market_cap'], (int, float, Decimal))
    
    def test_slickcharts_unavailable_hard_fail(self, test_db, mock_failing_slickcharts):
        """Test that SlickCharts unavailability causes hard failure."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock failing SlickCharts response
        with patch('requests.get', return_value=mock_failing_slickcharts):
            with pytest.raises(Exception) as exc_info:
                service.acquire_data_for_date(target_date)
            
            # Verify it's a hard failure with clear message
            assert "SlickCharts unavailable" in str(exc_info.value)
        
        # Verify no data was inserted into database
        stocks = test_db.execute_query("SELECT COUNT(*) as count FROM stocks WHERE date = ?", {'date': target_date.isoformat()})
        assert stocks[0]['count'] == 0
    
    def test_malformed_slickcharts_hard_fail(self, test_db):
        """Test that malformed SlickCharts data causes hard failure."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock response with malformed data
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<table><tr><td>Invalid</td></tr></table>"  # Missing required columns
        
        with patch('requests.get', return_value=mock_response):
            with patch('pandas.read_html', side_effect=ValueError("No tables found")):
                with pytest.raises(ValueError) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                assert "No tables found" in str(exc_info.value)
        
        # Verify no partial data was inserted
        stocks = test_db.execute_query("SELECT COUNT(*) as count FROM stocks WHERE date = ?", {'date': target_date.isoformat()})
        assert stocks[0]['count'] == 0
    
    def test_insufficient_slickcharts_symbols_fail(self, test_db):
        """Test that insufficient symbols from SlickCharts causes failure."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock response with insufficient symbols (< 100)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<table></table>"
        
        with patch('requests.get', return_value=mock_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock insufficient data (only 50 symbols)
                mock_df = pd.DataFrame({
                    'Symbol': [f'STOCK{i}' for i in range(50)],
                    'Weight': [f'{i/100:.2f}%' for i in range(50, 0, -1)],
                    'Price': [100.0 + i for i in range(50)]
                })
                mock_read_html.return_value = [mock_df]
                
                with pytest.raises(ValueError) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                assert "Insufficient" in str(exc_info.value) or "100" in str(exc_info.value)
    
    def test_no_fallback_sources_used(self, test_db):
        """Test that no fallback sources are used when SlickCharts fails."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock SlickCharts failure
        with patch('requests.get', side_effect=Exception("SlickCharts down")):
            # Mock other potential data sources to ensure they're not called
            with patch('yfinance.download', side_effect=AssertionError("Should not use yfinance fallback")):
                with patch('pandas_datareader.get_data_yahoo', side_effect=AssertionError("Should not use pandas_datareader fallback")):
                    
                    with pytest.raises(Exception) as exc_info:
                        service.acquire_data_for_date(target_date)
                    
                    # Verify it failed on SlickCharts, not on forbidden fallbacks
                    assert "SlickCharts" in str(exc_info.value)
    
    def test_market_cap_calculation_from_weight(self, test_db, mock_slickcharts_response):
        """Test that market cap is calculated correctly from SlickCharts weight."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        with patch('requests.get', return_value=mock_slickcharts_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock data with known weights
                mock_df = pd.DataFrame({
                    'Symbol': ['AAPL', 'MSFT'],
                    'Weight': ['7.12%', '6.89%'],  # These should convert to market caps
                    'Price': [175.25, 420.50]
                })
                mock_read_html.return_value = [mock_df]
                
                # Execute with known total market cap assumption
                result = service.acquire_data_for_date(target_date)
        
        # Verify market cap calculation
        stocks = test_db.execute_query("SELECT symbol, market_cap FROM stocks WHERE date = ? ORDER BY market_cap DESC", 
                                     {'date': target_date.isoformat()})
        
        assert len(stocks) == 2
        # AAPL should have higher market cap than MSFT based on weight
        assert stocks[0]['symbol'] == 'AAPL'
        assert stocks[0]['market_cap'] > stocks[1]['market_cap']


class TestGuardRailEnforcement:
    """Test that all guard rails are strictly enforced."""
    
    def test_exact_100_symbol_requirement(self, test_db):
        """Test that exactly 100 symbols are required for successful ingestion."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Test with 99 symbols (should fail)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<table></table>"
        
        with patch('requests.get', return_value=mock_response):
            with patch('pandas.read_html') as mock_read_html:
                mock_df = pd.DataFrame({
                    'Symbol': [f'STOCK{i}' for i in range(99)],  # Only 99
                    'Weight': [f'{i/100:.2f}%' for i in range(99, 0, -1)],
                    'Price': [100.0 + i for i in range(99)]
                })
                mock_read_html.return_value = [mock_df]
                
                with pytest.raises((ValueError, Exception)) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                # Should mention insufficient count
                error_msg = str(exc_info.value).lower()
                assert "insufficient" in error_msg or "100" in error_msg
    
    def test_no_computed_market_caps_allowed(self, test_db):
        """Test that market caps must come from SlickCharts only."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock SlickCharts with missing weight data
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<table></table>"
        
        with patch('requests.get', return_value=mock_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock data missing weight column (no market cap derivable)
                mock_df = pd.DataFrame({
                    'Symbol': [f'STOCK{i}' for i in range(100)],
                    'Price': [100.0 + i for i in range(100)]
                    # Missing 'Weight' column
                })
                mock_read_html.return_value = [mock_df]
                
                with pytest.raises((KeyError, ValueError)) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                # Should fail due to missing weight/market cap data
                error_msg = str(exc_info.value).lower()
                assert "weight" in error_msg or "market" in error_msg or "column" in error_msg
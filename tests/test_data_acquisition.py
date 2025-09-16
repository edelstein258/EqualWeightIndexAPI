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
                # Mock pandas parsing the HTML table with Market Cap column (strict requirement)
                mock_df = pd.DataFrame({
                    'Symbol': ['AAPL', 'MSFT', 'GOOGL'] + [f'STOCK{i}' for i in range(97)],
                    'Weight': ['7.12%', '6.89%', '4.22%'] + [f'{i/100:.2f}%' for i in range(97, 0, -1)],
                    'Market Cap': ['$3.24T', '$2.95T', '$1.89T'] + [f'${(200-i)}B' for i in range(97)],
                    'Price': [175.25, 420.50, 145.75] + [100.0 + i for i in range(97)]
                })
                mock_read_html.return_value = [mock_df]
                
                # Execute acquisition
                result = service.acquire_data_for_date(target_date)
        
        # Verify success
        assert result['success'] is True
        assert result['symbols_processed'] >= 100
        
        # Verify data in database has captured SlickCharts market caps (not derived)
        stocks = test_db.execute_query("SELECT symbol, market_cap FROM stocks WHERE date = ?", [target_date.isoformat()])
        assert len(stocks) >= 100
        
        # Verify market caps are captured directly from SlickCharts Market Cap column
        for stock in stocks[:3]:  # Check first 3
            assert stock['market_cap'] > 0
            assert isinstance(stock['market_cap'], (int, float, Decimal))
        
        # Verify AAPL has the highest market cap ($3.24T from mock data)
        aapl_stock = next((s for s in stocks if s['symbol'] == 'AAPL'), None)
        assert aapl_stock is not None
        assert aapl_stock['market_cap'] == 3_240_000_000_000  # $3.24T
    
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
        stocks = test_db.execute_query("SELECT COUNT(*) as count FROM stocks WHERE date = ?", [target_date.isoformat()])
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
                with pytest.raises(Exception) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                assert "SlickCharts unavailable" in str(exc_info.value) or "No tables found" in str(exc_info.value)
        
        # Verify no partial data was inserted
        stocks = test_db.execute_query("SELECT COUNT(*) as count FROM stocks WHERE date = ?", [target_date.isoformat()])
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
                    'Market Cap': [f'${(100+i)}B' for i in range(50)],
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
        
        # Mock SlickCharts failure - service should fail hard without trying alternatives
        with patch('requests.get', side_effect=Exception("SlickCharts down")):
            with pytest.raises(Exception) as exc_info:
                service.acquire_data_for_date(target_date)
            
            # Verify it failed on SlickCharts, showing strict SlickCharts-only approach
            assert "SlickCharts" in str(exc_info.value)
    
    def test_missing_market_cap_column_hard_fail(self, test_db, mock_slickcharts_response):
        """Test that missing Market Cap column causes hard failure (no derivation allowed)."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        with patch('requests.get', return_value=mock_slickcharts_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock data WITHOUT Market Cap column (should cause hard fail)
                mock_df = pd.DataFrame({
                    'Symbol': ['AAPL', 'MSFT'] + [f'STOCK{i}' for i in range(98)],
                    'Weight': ['7.12%', '6.89%'] + [f'{i/100:.2f}%' for i in range(98, 0, -1)],
                    'Price': [175.25, 420.50] + [100.0 + i for i in range(98)]
                    # Missing 'Market Cap' column - this should cause hard failure
                })
                mock_read_html.return_value = [mock_df]
                
                # Should fail due to missing Market Cap column
                with pytest.raises(ValueError) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                # Verify specific error about Market Cap requirement
                error_msg = str(exc_info.value)
                assert "Market Cap" in error_msg
                assert "missing required columns" in error_msg
                assert "Cannot derive market caps" in error_msg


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
                    'Market Cap': [f'${(100+i)}B' for i in range(99)],
                    'Price': [100.0 + i for i in range(99)]
                })
                mock_read_html.return_value = [mock_df]
                
                with pytest.raises((ValueError, Exception)) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                # Should mention insufficient count
                error_msg = str(exc_info.value).lower()
                assert "insufficient" in error_msg or "100" in error_msg
    
    def test_strict_market_cap_capture_only(self, test_db):
        """Test that market caps must be captured directly from SlickCharts Market Cap column."""
        service = DataAcquisitionService()
        service.db = test_db
        
        target_date = date(2025, 9, 16)
        
        # Mock SlickCharts with missing Market Cap column
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<table></table>"
        
        with patch('requests.get', return_value=mock_response):
            with patch('pandas.read_html') as mock_read_html:
                # Mock data missing Market Cap column (the strict requirement)
                mock_df = pd.DataFrame({
                    'Symbol': [f'STOCK{i}' for i in range(100)],
                    'Weight': [f'{i/100:.2f}%' for i in range(100, 0, -1)],
                    'Price': [100.0 + i for i in range(100)]
                    # Missing 'Market Cap' column - should cause hard failure
                })
                mock_read_html.return_value = [mock_df]
                
                with pytest.raises(ValueError) as exc_info:
                    service.acquire_data_for_date(target_date)
                
                # Should fail specifically due to missing Market Cap column
                error_msg = str(exc_info.value)
                assert "Market Cap" in error_msg
                assert "missing required columns" in error_msg
                assert "Cannot derive market caps" in error_msg

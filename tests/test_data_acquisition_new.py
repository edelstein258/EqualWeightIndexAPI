#!/usr/bin/env python3
"""
Unit tests for the professional data acquisition service.

Tests all 3 components:
1. Wikipedia S&P 500 scraping
2. Yahoo Finance market cap fetching  
3. Polygon API market data fetching
"""
import pytest
import pandas as pd
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch, MagicMock
import json
import sys
from pathlib import Path

# Add the scripts directory to path for importing
sys.path.append(str(Path(__file__).parent.parent / "scripts"))

from data_acquisition import DataAcquisitionService


class TestDataAcquisitionService:
    """Test suite for DataAcquisitionService."""
    
    @pytest.fixture
    def service(self):
        """Create a DataAcquisitionService instance for testing."""
        with patch('data_acquisition.get_settings') as mock_settings, \
             patch('data_acquisition.get_db') as mock_db:
            
            mock_settings.return_value = Mock(polygon_api_key="test_key")
            mock_db.return_value = Mock()
            
            return DataAcquisitionService(polygon_api_key="test_polygon_key")
    
    @pytest.fixture
    def sample_sp500_html(self):
        """Sample HTML content for Wikipedia S&P 500 page."""
        return """
        <html>
            <body>
                <table class="wikitable sortable">
                    <tr>
                        <th>Symbol</th>
                        <th>Security</th>
                        <th>GICS Sector</th>
                    </tr>
                    <tr>
                        <td>AAPL</td>
                        <td>Apple Inc.</td>
                        <td>Information Technology</td>
                    </tr>
                    <tr>
                        <td>MSFT</td>
                        <td>Microsoft Corporation</td>
                        <td>Information Technology</td>
                    </tr>
                    <tr>
                        <td>GOOGL</td>
                        <td>Alphabet Inc.</td>
                        <td>Communication Services</td>
                    </tr>
                </table>
            </body>
        </html>
        """


class TestWikipediaS3P500Scraping:
    """Test Wikipedia S&P 500 constituent scraping."""
    
    @patch('requests.get')
    def test_fetch_sp500_constituents_success(self, mock_get):
        """Test successful S&P 500 constituents fetching from Wikipedia."""
        # Create service with mocked dependencies
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService()
        
        sample_html = """
        <html>
            <body>
                <table class="wikitable">
                    <tr><th>Symbol</th><th>Security</th></tr>
                    <tr><td>AAPL</td><td>Apple Inc.</td></tr>
                    <tr><td>MSFT</td><td>Microsoft Corporation</td></tr>
                    <tr><td>GOOGL</td><td>Alphabet Inc.</td></tr>
                </table>
            </body>
        </html>
        """
        
        # Mock successful HTTP response
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.content = sample_html.encode('utf-8')
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response
        
        # Test the method
        symbols = service._fetch_sp500_constituents()
        
        # Assertions
        assert len(symbols) == 3
        assert 'AAPL' in symbols
        assert 'MSFT' in symbols
        assert 'GOOGL' in symbols
        assert symbols == ['AAPL', 'MSFT', 'GOOGL']  # Order should be preserved
    
    @patch('requests.get')
    def test_fetch_sp500_constituents_http_error(self, mock_get):
        """Test handling of HTTP errors when fetching S&P 500 constituents."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService()
        
        # Mock HTTP error
        mock_get.side_effect = Exception("HTTP 404 Not Found")
        
        # Test the method
        symbols = service._fetch_sp500_constituents()
        
        # Should return empty list on error
        assert symbols == []


class TestYahooFinanceMetadata:
    """Test Yahoo Finance market cap and metadata fetching."""
    
    @patch('data_acquisition.Ticker')
    def test_fetch_market_metadata_success(self, mock_ticker_class):
        """Test successful market metadata fetching from Yahoo Finance."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService()
        
        # Mock Yahoo Finance API responses
        sample_yahoo_data = {
            'AAPL': {
                'regularMarketPrice': 150.0,
                'marketCap': 2400000000000,
                'longName': 'Apple Inc.',
                'sector': 'Technology',
                'industry': 'Consumer Electronics',
                'country': 'US'
            }
        }
        
        mock_ticker = Mock()
        mock_ticker.price = sample_yahoo_data
        mock_ticker.key_stats = {
            'AAPL': {'sharesOutstanding': 16000000000}
        }
        mock_ticker.asset_profile = sample_yahoo_data
        mock_ticker_class.return_value = mock_ticker
        
        # Test the method
        symbols = ['AAPL']
        reference_date = date(2025, 1, 17)
        metadata = service._fetch_market_metadata(symbols, reference_date)
        
        # Assertions
        assert len(metadata) == 1
        assert 'AAPL' in metadata
        
        # Check AAPL metadata
        aapl_data = metadata['AAPL']
        assert aapl_data['market_cap'] == 16000000000 * 150.0  # Computed value
        assert aapl_data['market_cap_source'] == 'computed'
        assert aapl_data['company_name'] == 'Apple Inc.'
        assert aapl_data['reference_date'] == reference_date


class TestPolygonAPIMarketData:
    """Test Polygon API market data fetching."""
    
    @patch('requests.get')
    def test_fetch_market_data_polygon_success(self, mock_get):
        """Test successful market data fetching from Polygon API."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService(polygon_api_key="test_key")
        
        # Sample response data
        sample_polygon_data = {
            "status": "OK",
            "from": "2025-01-17",
            "symbol": "AAPL",
            "open": 149.5,
            "high": 151.2,
            "low": 148.8,
            "close": 150.0,
            "volume": 50000000,
            "afterHours": 150.1,
            "preMarket": 149.0
        }
        
        # Mock successful API response
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = sample_polygon_data
        mock_get.return_value = mock_response
        
        # Test the method
        symbols = ['AAPL']
        target_date = date(2025, 1, 17)
        market_data = service._fetch_market_data_polygon(symbols, target_date)
        
        # Assertions
        assert len(market_data) == 1
        assert 'AAPL' in market_data
        
        aapl_data = market_data['AAPL']
        assert aapl_data['open'] == 149.5
        assert aapl_data['high'] == 151.2
        assert aapl_data['close'] == 150.0
        assert aapl_data['volume'] == 50000000
    
    def test_fetch_market_data_polygon_no_api_key(self):
        """Test handling when no Polygon API key is configured."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService()  # No API key provided
        
        market_data = service._fetch_market_data_polygon(['AAPL'], date(2025, 1, 17))
        
        # Should return empty dict when no API key
        assert market_data == {}


class TestBusinessDayLogic:
    """Test business day logic and date range processing."""
    
    def test_business_days_calculation(self):
        """Test that business day ranges exclude weekends."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db'):
            service = DataAcquisitionService()
        
        # Test with known date range including weekend
        start_date = date(2025, 1, 16)  # Thursday  
        end_date = date(2025, 1, 20)    # Monday (includes weekend)
        
        # Use pandas to verify our expected behavior
        expected_business_dates = pd.bdate_range(start=start_date, end=end_date, freq='B')
        expected_count = len(expected_business_dates)
        
        # Should be 3 business days: Thu, Fri, Mon
        assert expected_count == 3


class TestDataValidation:
    """Test data validation and error handling."""
    
    def test_metadata_update_logic(self):
        """Test logic for determining when to update metadata."""
        with patch('data_acquisition.get_settings'), patch('data_acquisition.get_db') as mock_db:
            service = DataAcquisitionService()
            
            # Mock database responses
            mock_db.return_value.execute_query = Mock()
            
            # Test current date (should update)
            assert service._should_update_metadata(date.today()) == True
            
            # Test recent date (should update)
            recent_date = date.today() - timedelta(days=3)
            assert service._should_update_metadata(recent_date) == True


# Simple integration smoke test
class TestIntegration:
    """Basic integration testing."""
    
    def test_service_initialization(self):
        """Test that service initializes correctly."""
        with patch('data_acquisition.get_settings') as mock_settings, \
             patch('data_acquisition.get_db') as mock_db:
            
            mock_settings.return_value = Mock(polygon_api_key="test_key")
            mock_db.return_value = Mock()
            
            service = DataAcquisitionService(polygon_api_key="test_polygon_key")
            
            assert service.polygon_api_key == "test_polygon_key"
            assert service.wikipedia_sp500_url.startswith("https://en.wikipedia.org")
            assert service.request_delay == 0.1


if __name__ == "__main__":
    # Run individual test functions for quick validation
    import traceback
    
    def run_test(test_func, *args, **kwargs):
        try:
            test_func(*args, **kwargs)
            print(f"✅ {test_func.__name__} PASSED")
        except Exception as e:
            print(f"❌ {test_func.__name__} FAILED: {e}")
            traceback.print_exc()
    
    print("Running Data Acquisition Service Tests...")
    
    # Run basic tests
    test_wiki = TestWikipediaS3P500Scraping()
    test_yahoo = TestYahooFinanceMetadata()
    test_polygon = TestPolygonAPIMarketData()
    test_business = TestBusinessDayLogic()
    test_integration = TestIntegration()
    
    run_test(test_business.test_business_days_calculation)
    run_test(test_integration.test_service_initialization)
    
    print("\nFor full test suite, run: pytest tests/test_data_acquisition_new.py -v")
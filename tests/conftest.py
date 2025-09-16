"""
Test configuration and fixtures for Equal Weight Index API.
Uses fakeredis for Redis mocking - no Docker Redis needed for tests.
"""
import pytest
import fakeredis
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
import pandas as pd

from app.main import app
from app.core.database import DatabaseManager
from app.core.cache import CacheManager


@pytest.fixture
def fake_redis():
    """Provide a fake Redis instance for testing."""
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def test_cache(fake_redis):
    """Provide a CacheManager instance with fake Redis."""
    cache = CacheManager()
    cache.redis = fake_redis
    return cache


@pytest.fixture
def test_db():
    """Provide a test database manager with in-memory DuckDB."""
    db = DatabaseManager()
    # Override to use in-memory database
    db._connection = None
    with patch.object(db, 'get_connection') as mock_conn:
        import duckdb
        conn = duckdb.connect(':memory:')
        mock_conn.return_value = conn
        
        # Initialize schema
        db.initialize_schema()
        yield db
        
        # Cleanup
        conn.close()


@pytest.fixture
def test_client(test_db, test_cache):
    """Provide FastAPI test client with mocked dependencies."""
    with patch('app.core.database.get_db', return_value=test_db):
        with patch('app.core.cache.get_cache', return_value=test_cache):
            yield TestClient(app)


@pytest.fixture
def sample_slickcharts_data():
    """Provide mock SlickCharts data for testing."""
    return {
        'Symbol': ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA'] + [f'STOCK{i}' for i in range(95)],
        'Weight': ['7.12%', '6.89%', '4.22%', '3.87%', '3.45%'] + [f'{i/100:.2f}%' for i in range(95, 0, -1)],
        'Price': [175.25, 420.50, 145.75, 155.25, 875.50] + [100.0 + i for i in range(95)]
    }


@pytest.fixture
def sample_stock_data():
    """Provide sample stock data for database testing."""
    base_date = date(2025, 9, 16)
    stocks = []
    daily_data = []
    
    for i, symbol in enumerate(['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA'] + [f'STOCK{i}' for i in range(95)]):
        market_cap = Decimal(str(3000000000000 - i * 10000000000))  # Decreasing market caps
        price = Decimal(str(175.25 - i * 0.5))
        
        stocks.append({
            'symbol': symbol,
            'date': base_date,
            'company_name': f'{symbol} Corp',
            'sector': 'Technology',
            'industry': 'Software',
            'market_cap': market_cap,
            'shares_outstanding': 15000000000,
            'sp500_weight': Decimal('0.07') - Decimal(str(i * 0.001)),
            'sp500_rank': i + 1,
            'country': 'US'
        })
        
        daily_data.append({
            'symbol': symbol,
            'date': base_date,
            'open_price': price + Decimal('1.0'),
            'high_price': price + Decimal('2.0'),
            'low_price': price - Decimal('1.0'),
            'close_price': price,
            'adjusted_close': price,
            'volume': 50000000,
            'shares_outstanding': 15000000000,
            'market_cap': market_cap
        })
    
    return stocks, daily_data


@pytest.fixture
def mock_slickcharts_response(sample_slickcharts_data):
    """Mock SlickCharts HTTP response."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.raise_for_status.return_value = None
    
    # Create HTML table that pandas can parse
    html_content = "<table>"
    html_content += "<tr><th>Symbol</th><th>Weight</th><th>Price</th></tr>"
    for i in range(len(sample_slickcharts_data['Symbol'])):
        html_content += f"<tr><td>{sample_slickcharts_data['Symbol'][i]}</td>"
        html_content += f"<td>{sample_slickcharts_data['Weight'][i]}</td>"
        html_content += f"<td>{sample_slickcharts_data['Price'][i]}</td></tr>"
    html_content += "</table>"
    
    mock_response.text = html_content
    return mock_response


@pytest.fixture
def mock_failing_slickcharts():
    """Mock failing SlickCharts response for guard rail testing."""
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.raise_for_status.side_effect = Exception("SlickCharts unavailable")
    return mock_response
# Equal Weight Index API

A backend service that tracks and manages a custom equal-weighted stock index comprising the top 100 US stocks by daily market capitalization. The index maintains equal notional weights and updates daily to reflect market cap changes and rebalance composition.

## Features

- **Dynamic Index Construction**: Build equal-weighted index for any date or date range
- **Historical Performance**: Track daily returns and cumulative performance
- **Composition Management**: Monitor which stocks are in the index and detect changes
- **Data Export**: Export data to well-formatted Excel files
- **Caching**: Redis-based caching for improved performance
- **REST API**: Clean, documented RESTful endpoints

## Tech Stack

- **Backend**: Python, FastAPI
- **Database**: DuckDB (analytical workloads optimized)
- **Cache**: Redis
- **Data Processing**: Pandas, Polars
- **Data Sources**: Yahoo Finance, Alpha Vantage, IEX Cloud, Polygon (configurable)
- **Export**: Excel (xlsx) with openpyxl/xlsxwriter
- **Containerization**: Docker, Docker Compose

## Project Structure

```
EqualWeightIndexAPI/
├── app/
│   ├── api/                    # API routes and endpoints
│   │   ├── __init__.py
│   │   └── routes.py          # Main API endpoints
│   ├── core/                  # Core application components
│   │   ├── __init__.py
│   │   ├── config.py          # Configuration management
│   │   ├── database.py        # DuckDB connection and operations
│   │   └── cache.py           # Redis cache management
│   ├── models/                # Data models and schemas
│   │   ├── __init__.py
│   │   └── schemas.py         # Pydantic models
│   ├── services/              # Business logic services (TBD)
│   ├── utils/                 # Utility functions (TBD)
│   ├── __init__.py
│   └── main.py               # FastAPI application entry point
├── data/
│   └── schema.sql            # Database schema definition
├── scripts/
│   └── data_acquisition.py   # Background data collection job
├── tests/                    # Test files (TBD)
├── docker-compose.yml        # Docker services configuration
├── Dockerfile               # Container definition
├── requirements.txt         # Python dependencies
├── .env.example            # Environment variables template
├── .env                    # Local environment variables
├── .gitignore
└── README.md
```

## Database Schema

The application uses DuckDB with the following main tables:

### Core Tables

1. **stocks** - Stock metadata (symbol, company name, sector, industry)
2. **daily_stock_data** - Daily OHLCV data, volume, market cap
3. **index_compositions** - Daily index composition (top 100 stocks with equal weights)
4. **index_performance** - Daily index performance metrics
5. **composition_changes** - Tracking of stocks entering/exiting the index

### Key Views

- **latest_top_100_stocks** - Current top 100 stocks by market cap
- **index_composition_detailed** - Enriched composition data with metadata
- **index_performance_analytics** - Performance data with moving averages
- **composition_changes_summary** - Summarized composition changes

## API Endpoints

### Index Construction
- `POST /api/v1/build-index` - Build index for date range

### Index Data Retrieval
- `GET /api/v1/index-performance` - Get performance data
- `GET /api/v1/index-composition` - Get composition for specific date  
- `GET /api/v1/composition-changes` - Get composition changes

### Data Export
- `POST /api/v1/export-data` - Export data to Excel
- `GET /api/v1/download-export/{filename}` - Download exported file

### Utilities
- `GET /health` - Health check
- `GET /api/v1/cache/stats` - Cache statistics
- `POST /api/v1/cache/clear` - Clear cache
- `GET /api/v1/database/stats` - Database statistics

## Setup Instructions

### Local Development

1. **Clone and setup**
   ```bash
   git clone <repository-url>
   cd EqualWeightIndexAPI
   ```

2. **Create virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment**
   ```bash
   cp .env.example .env
   # Edit .env with your configuration
   ```

5. **Install and start Redis** (required for caching)
   - Windows: Download from https://redis.io/download
   - macOS: `brew install redis && brew services start redis`
   - Linux: `sudo apt-get install redis-server`

6. **Run the application**
   ```bash
   python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

7. **Initialize database** (automatic on first startup)
   The database schema will be created automatically when the app starts.

### Docker Setup

1. **Build and run with Docker Compose**
   ```bash
   docker-compose up --build
   ```

2. **Run data acquisition job**
   ```bash
   docker-compose --profile data-job run data-acquisition --days 30
   ```

### Data Acquisition

Run the data collection script to populate the database:

```bash
# Evaluate available data sources
python scripts/data_acquisition.py --evaluate-only

# Fetch last 30 days of data
python scripts/data_acquisition.py --days 30

# Force update existing data
python scripts/data_acquisition.py --days 30 --force
```

## Configuration

Key environment variables:

```env
# Database
DATABASE_URL=duckdb:///data/stock_index.duckdb

# Redis
REDIS_URL=redis://localhost:6379/0

# API
API_HOST=0.0.0.0
API_PORT=8000

# Data Sources (optional API keys)
ALPHA_VANTAGE_API_KEY=your_key_here
IEX_CLOUD_API_KEY=your_key_here
POLYGON_API_KEY=your_key_here

# Settings
HISTORICAL_DAYS=30
TOP_STOCKS_COUNT=100
INITIAL_INDEX_VALUE=1000.0
```

## Data Sources

The application supports multiple data sources with automatic evaluation:

1. **Yahoo Finance** (yfinance) - Free, reliable, global coverage
2. **Alpha Vantage** - Free tier available, professional data
3. **IEX Cloud** - Reliable, US-focused, paid
4. **Polygon** - Professional grade, requires subscription

## Equal Weight Index Logic

The equal-weighted index follows these principles:

1. **Daily Selection**: Select top 100 US stocks by market capitalization each day
2. **Equal Weighting**: Each stock gets exactly 1% weight (1/100 = 0.01)
3. **Notional Calculation**: Calculate shares needed for equal dollar amounts
4. **Rebalancing**: Daily rebalancing to maintain equal weights
5. **Change Detection**: Track when stocks enter/exit the top 100

### Index Calculation

```
For each stock in top 100:
- Weight = 1/100 = 0.01 (1%)
- Notional Value = Total Index Value × Weight
- Shares in Index = Notional Value ÷ Stock Price

Daily Return = (Today's Index Value / Yesterday's Index Value) - 1
Cumulative Return = (Current Index Value / Initial Index Value) - 1
```

## API Usage Examples

### Build Index
```bash
curl -X POST "http://localhost:8000/api/v1/build-index" \
  -H "Content-Type: application/json" \
  -d '{
    "start_date": "2023-01-01",
    "end_date": "2023-01-31"
  }'
```

### Get Performance Data
```bash
curl "http://localhost:8000/api/v1/index-performance?start_date=2023-01-01&end_date=2023-01-31"
```

### Get Composition
```bash
curl "http://localhost:8000/api/v1/index-composition?date=2023-01-15"
```

### Export Data
```bash
curl -X POST "http://localhost:8000/api/v1/export-data" \
  -H "Content-Type: application/json" \
  -d '{
    "start_date": "2023-01-01",
    "end_date": "2023-01-31",
    "include_performance": true,
    "include_compositions": true,
    "include_changes": true
  }'
```

## Development Status

### ✅ Completed
- Project structure and configuration
- DuckDB schema design and optimization
- FastAPI application with health checks
- Pydantic models for all data structures
- Redis cache management
- Database connection and query management
- API endpoint scaffolding
- Docker configuration
- Comprehensive documentation

### 🚧 In Progress
- Data acquisition implementation
- Index construction logic
- API endpoint implementations
- Excel export functionality
- Caching integration

### 📋 Planned
- Unit and integration tests
- Performance optimization
- Monitoring and logging improvements
- Production deployment guides
- API rate limiting
- Authentication/authorization

## Production Considerations

For production deployment, consider:

1. **Scaling**: Use connection pooling, horizontal scaling
2. **Security**: Add authentication, rate limiting, input validation
3. **Monitoring**: Implement metrics, alerting, health checks
4. **Data**: Set up automated data backups, archival policies
5. **Performance**: Optimize queries, implement proper indexing
6. **Reliability**: Add circuit breakers, retry mechanisms

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## License

[Add your license information here]

## Support

For questions or issues, please [create an issue](link-to-issues) or contact [contact-info].

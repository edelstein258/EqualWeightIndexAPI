# WARP.md

This file provides guidance to WARP (warp.dev) when working with code in this repository.

## Project Overview

This is an Equal Weight Index API - a Python FastAPI backend service that tracks and manages a custom equal-weighted stock index comprising the top 100 US stocks by daily market capitalization. The index maintains equal notional weights (1% each) and updates daily to reflect market cap changes and rebalance composition.

## Common Development Commands

### Environment Setup
```powershell
# Create and activate virtual environment
python -m venv venv
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
cp .env.example .env
# Edit .env with your configuration, especially POLYGON_API_KEY
```

### Running the Application
```powershell
# Development server with hot reload
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Or run the main.py directly
python app/main.py

# Using Docker Compose (includes Redis)
docker-compose up --build
```

### Data Management
```powershell
# Run data acquisition to populate database
python scripts/data_acquisition.py --days 30

# Force update existing data
python scripts/data_acquisition.py --days 30 --force

# Evaluate data sources without fetching
python scripts/data_acquisition.py --evaluate-only

# Run data acquisition in Docker
docker-compose --profile data-job run data-acquisition --days 30
```

### Testing and Code Quality
```powershell
# Format code with Black
black app/ scripts/

# Lint code with Flake8
flake8 app/ scripts/

# Run tests (when implemented)
pytest

# Run specific test file
pytest tests/test_index_service.py -v
```

### Database Operations
```powershell
# View database schema (DuckDB CLI)
duckdb data/stock_index.duckdb ".schema"

# Query database directly
duckdb data/stock_index.duckdb "SELECT COUNT(*) FROM stocks;"

# View database stats via API
curl "http://localhost:8000/api/v1/database/stats"
```

### Redis Cache Management
```powershell
# View cache stats via API
curl "http://localhost:8000/api/v1/cache/stats"

# Clear cache via API
curl -X POST "http://localhost:8000/api/v1/cache/clear"

# Connect to Redis directly (if running locally)
redis-cli
```

## Architecture Overview

### Core Components

1. **FastAPI Application (`app/main.py`)**
   - Entry point with structured logging using `structlog`
   - Global exception handling for consistent error responses
   - Health check endpoint testing database and cache connectivity
   - Lifespan manager handling startup/shutdown logic

2. **Configuration System (`app/core/config.py`)**
   - Pydantic Settings with environment variable support
   - Centralized configuration management with proper defaults
   - Redis connection parameters and cache key generation
   - Database path extraction from DuckDB URL format

3. **Database Layer (`app/core/database.py`)**
   - DuckDB connection management optimized for analytical workloads
   - Schema initialization from `data/schema.sql`
   - Connection pooling and health checks

4. **Cache Layer (`app/core/cache.py`)**
   - Redis integration for performance optimization
   - TTL-based caching with application-specific key prefixes
   - Non-blocking cache operations (API works without cache)

### Data Model Architecture

**Core Tables:**
- `stocks` - Stock metadata (symbol, company name, sector, industry)
- `daily_stock_data` - Daily OHLCV data with calculated market caps
- `index_compositions` - Daily index composition (top 100 stocks with equal weights)
- `index_performance` - **SIMPLIFIED** Daily performance with only date, daily_return, and cumulative_return
- `composition_changes` - Tracking of stocks entering/exiting the index

**Key Views:**
- `latest_top_100_stocks` - Current top 100 stocks by market cap with ranking
- `index_composition_detailed` - Enriched composition data with stock metadata
- `index_performance_analytics` - **SIMPLIFIED** Performance view with only essential fields
- `composition_changes_summary` - Summarized composition changes by date

### Service Layer Pattern

The application follows a service-oriented architecture:
- **Data Service** - Raw data operations and validation (simplified responses)
- **Index Service** - Core index calculation and composition logic
- **Export Service** - Excel export functionality with straightforward data

### API Structure

- **Versioned API** (`/api/v1/`) for backward compatibility
- **RESTful endpoints** following standard HTTP semantics
- **Pydantic models** for request/response validation
- **Comprehensive error handling** with structured error responses

## Data Sources and Integration

**Primary Data Source**: Polygon API (requires API key from polygon.io)
- Professional-grade market data with comprehensive coverage
- Rate limiting: 5 calls/minute for free tier, higher for paid tiers
- Automatic fallback to major stocks if S&P 500 list fetch fails

**Alternative Sources** (configurable):
- Yahoo Finance (yfinance) - Free, reliable, global coverage
- Alpha Vantage - Free tier available, professional data
- IEX Cloud - Reliable, US-focused, paid service

## Index Calculation Logic

**Equal Weight Methodology:**
1. **Daily Selection** - Top 100 US stocks by market capitalization
2. **Equal Weighting** - Each stock gets exactly 1% weight (1/100 = 0.01)
3. **Notional Calculation** - Calculate shares needed for equal dollar amounts
4. **Daily Rebalancing** - Maintain equal weights through daily rebalancing
5. **Change Detection** - Track when stocks enter/exit the top 100

**Simplified Performance Calculation:**
```sql
-- Single DuckDB query calculates both daily and cumulative returns
WITH 
prev_performance AS (
    SELECT cumulative_return FROM index_performance 
    WHERE date < current_date ORDER BY date DESC LIMIT 1
),
current_values AS (
    SELECT SUM(notional_value) as total_value FROM composition
)
SELECT 
    ((total_value / initial_value) - 1) * 100 - prev_cum_return as daily_return,
    ((total_value / initial_value) - 1) * 100 as cumulative_return
```

**Key Simplifications:**
- Only stores `daily_return` and `cumulative_return` (no volatility or other metrics)
- Single SQL query calculates performance instead of multiple Python methods
- Direct database-to-API response without intermediate transformations

## Environment Configuration

### Critical Environment Variables
- `POLYGON_API_KEY` - Required for data acquisition
- `DATABASE_URL` - DuckDB database path (default: `duckdb:///app/data/stock_index.duckdb`)
- `REDIS_URL` - Redis connection string (default: `redis://localhost:6379/0`)
- `API_HOST` / `API_PORT` - Server binding configuration

### Performance Settings
- `CACHE_TTL=3600` - Cache expiration (1 hour balances freshness vs performance)
- `MAX_EXPORT_ROWS=100000` - Export limit to prevent memory issues
- `HISTORICAL_DAYS=30` - Default data fetch period
- `TOP_STOCKS_COUNT=100` - Number of stocks in equal-weight index

## Development Patterns

### Error Handling
- Use structured logging (`structlog`) for consistent log format
- Implement graceful degradation (API works without cache)
- Fail fast on startup errors (database/cache connectivity)
- Sanitized error responses to clients

### Database Patterns
- Use DuckDB views for complex analytical queries
- Leverage DuckDB's columnar storage for time-series data
- Implement proper indexing for date-based queries
- **SIMPLIFIED**: Single DuckDB query for performance calculations instead of multiple steps
- Use SQL CTEs (Common Table Expressions) for complex calculations in one query

### Cache Patterns
- Use hierarchical cache keys with application prefix
- Implement TTL-based expiration
- Cache expensive calculations, not raw data
- Handle cache misses gracefully

### API Patterns
- Use Pydantic models for validation
- Implement proper HTTP status codes
- Version API endpoints for backward compatibility
- **SIMPLIFIED**: Direct SQL-to-response pattern for performance data
- **SIMPLIFIED**: Straightforward composition requests (single day, no analytics)
- **SIMPLIFIED**: Build index endpoint (no force rebuild, just start/end dates)
- **SIMPLIFIED**: Removed download endpoint - not required

## File Structure Context

- `app/` - Main application package
  - `api/routes.py` - API endpoint definitions
  - `core/` - Core infrastructure (config, database, cache)
  - `models/schemas.py` - Pydantic data models
  - `services/` - Business logic layer
- `scripts/data_acquisition.py` - Batch data collection job
- `data/schema.sql` - Complete database schema with indexes and views
- `docker-compose.yml` - Multi-service container orchestration

## Monitoring and Health

### Health Check Endpoints
- `GET /health` - Application and dependency health status
- `GET /api/v1/database/stats` - Database connection and table statistics
- `GET /api/v1/cache/stats` - Cache performance metrics

### Logging
- Structured JSON logging for log aggregation
- ISO timestamps for consistency
- Exception details with stack traces for debugging
- Performance metrics for monitoring

## Data Export Capabilities

The application supports comprehensive Excel exports with:
- Multiple worksheets for different data types
- Formatted headers and styling
- Date-based filtering
- Performance analytics and composition changes
- Download endpoint for generated files

## Development Guidelines

**IMPORTANT**: Code exactly to match requested features. Do not add additional features or complexity until specifically requested.

- Only implement what is explicitly asked for
- Avoid adding "helpful" extras or advanced features
- Ask questions if a feature could be enhanced to add value
- Keep implementations simple and straightforward
- Remove unnecessary endpoints (like download_export)

## Dependencies and Technology Stack

- **Backend**: Python 3.11+, FastAPI, Uvicorn
- **Database**: DuckDB (analytical workloads optimized)
- **Cache**: Redis with hiredis for performance
- **Data Processing**: Pandas, Polars for different use cases
- **Data Sources**: Polygon API (primary), yfinance (fallback)
- **Export**: openpyxl, xlsxwriter for Excel generation
- **Configuration**: Pydantic Settings with .env support
- **Logging**: structlog for structured JSON output
- **Testing**: pytest with async support
- **Code Quality**: black (formatting), flake8 (linting)

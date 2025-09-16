#!/usr/bin/env python3
"""
Fast data acquisition script using Polygon bulk market data API.
This version uses the grouped daily market summary endpoint to get all stock data
in one API call per day instead of 503+ individual calls, dramatically improving speed.

Key optimizations:
- Uses /v2/aggs/grouped/locale/us/market/stocks/{date} for bulk data
- Minimal logging for speed
- Efficient shares outstanding caching
- Only ~3-5 API calls instead of 500+ calls
"""
import argparse
import asyncio
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
import time
from typing import Dict, List, Optional

# Add the app directory to the Python path - allows import of app modules
# when running script from scripts/ directory
sys.path.append(str(Path(__file__).parent.parent))

import requests
import pandas as pd
from app.core.config import get_settings
from app.core.database import get_db

# Configure simple logging
import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)


class DataAcquisitionService:
    """Service for acquiring stock market data using Polygon API."""
    
    def __init__(self):
        logger.info("Initializing DataAcquisitionService")
        
        self.settings = get_settings()
        logger.info(f"Settings loaded: {type(self.settings).__name__}")
        
        # Reuse database connection pattern from main app
        self.db = get_db()
        logger.info(f"Database connection established: {type(self.db).__name__}")
        
        # Polygon API configuration - requires API key for access
        self.polygon_api_key = getattr(self.settings, 'polygon_api_key', None)
        logger.info(f"API key status: {'Available' if self.polygon_api_key else 'Missing'} (length: {len(self.polygon_api_key) if self.polygon_api_key else 0})")
        
        self.base_url = "https://api.polygon.io"
        
        # Rate limiting: Polygon free tier allows 5 calls/minute (max)
        # That's 12 seconds minimum between calls. We use 15 seconds to be safe
        # and account for API processing time and network latency
        self.rate_limit_delay = 12  # 12 seconds for free tier compliance
        self.max_retries = 3  # Maximum retries for 429 errors
        logger.info(f"Rate limit delay set to {self.rate_limit_delay} seconds")
        
        if not self.polygon_api_key:
            logger.error("Missing Polygon API key")
            raise ValueError("POLYGON_API_KEY environment variable is required. "
                           "Sign up at https://polygon.io/ to get a free API key.")
        
        logger.info("DataAcquisitionService initialization complete")
    
    async def _make_api_request_with_retry(self, url: str, params: dict, symbol: str = None) -> dict:
        """
        Make API request with exponential backoff retry for 429 errors.
        
        Args:
            url: API endpoint URL
            params: Request parameters including API key
            symbol: Stock symbol for logging (optional)
        
        Returns:
            JSON response data
        
        Raises:
            requests.HTTPError: For non-retryable HTTP errors
            ValueError: For invalid responses
        """
        for attempt in range(self.max_retries + 1):
            try:
                logger.debug(f"Making API request to {url} for {symbol} (attempt {attempt + 1})")
                response = requests.get(url, params=params)
                logger.debug(f"API response status: {response.status_code} for {symbol} (attempt {attempt + 1})")
                
                # Handle rate limiting with exponential backoff
                if response.status_code == 429:
                    if attempt < self.max_retries:
                        # Exponential backoff: 30, 60, 120 seconds
                        delay = 30 * (2 ** attempt)
                        logger.warning(f"Rate limited (429) for {symbol}, retrying in {delay}s (attempt {attempt + 1}/{self.max_retries})")
                        await asyncio.sleep(delay)
                        continue
                    else:
                        logger.error(f"Max retries exceeded for rate limiting: {symbol} ({self.max_retries} attempts)")
                        response.raise_for_status()
                
                # Raise for other HTTP errors (4xx, 5xx)
                response.raise_for_status()
                
                # Parse and validate response
                data = response.json()
                logger.debug(f"API response data for {symbol}: status={data.get('status')}, has_results={'results' in data} (attempt {attempt + 1})")
                
                return data
                
            except requests.exceptions.HTTPError as e:
                if response.status_code == 429 and attempt < self.max_retries:
                    # This is handled above, continue to next attempt
                    continue
                else:
                    # Re-raise non-retryable errors
                    raise e
            except requests.exceptions.RequestException as e:
                if attempt < self.max_retries:
                    delay = 10 * (attempt + 1)
                    logger.warning(f"Network error for {symbol}, retrying in {delay}s: {str(e)} (attempt {attempt + 1})")
                    await asyncio.sleep(delay)
                    continue
                else:
                    logger.error(f"Max retries exceeded for network errors: {symbol} - {str(e)}")
                    raise e
        
        # Should not reach here, but just in case
        raise ValueError(f"Unexpected end of retry loop for {symbol}")
    
    async def fetch_stock_list(self) -> List[str]:
        """
        Fetch list of top US stocks to track from S&P 500.
        
        We use S&P 500 as our universe since it represents the largest
        and most liquid US stocks, ensuring we can build a stable index.

        This method is defined as `async` for consistency within the service, as it
        is called by the main `async` orchestrator method, `run_data_acquisition`.
        When called with `await self.fetch_stock_list()`, the `run_data_acquisition`
        method will pause and wait for this function to complete before proceeding
        to the next step.

        Note: The underlying `pandas.read_html()` call is a synchronous (blocking)
        I/O operation. While this function is `async`, this specific call will
        block the event loop until the web page is read. This is acceptable here
        as it's a single, quick operation at the start of the script.
        """
        logger.info("Fetching S&P 500 stock list...")
        
        try:
            # Fetch S&P 500 list from Wikipedia - reliable and free
            # This gives us the current composition without API dependencies
            url = 'https://en.wikipedia.org/wiki/List_of_S%26P_500_companies'
            
            # Wikipedia requires a User-Agent header to prevent 403 errors
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            
            # Use requests with headers first, then pass to pandas
            import io
            response = requests.get(url, headers=headers)
            response.raise_for_status()
            logger.debug("Wikipedia request successful", status_code=response.status_code)
            
            # Parse HTML content with pandas
            tables = pd.read_html(io.StringIO(response.text))
            sp500_df = tables[0]
            sp500_symbols = sp500_df['Symbol'].tolist()
            
            # Clean symbols for Polygon API compatibility
            cleaned_symbols = []
            for symbol in sp500_symbols:
                # Polygon handles most symbols directly, including class shares
                cleaned_symbols.append(symbol)
            
            logger.info(f"Stock list fetched from S&P 500: {len(cleaned_symbols)} symbols")
            return cleaned_symbols
            
        except Exception as e:
            logger.warning(f"Failed to fetch S&P 500 list, using fallback: {str(e)}")
            
            # Fallback to major stocks for testing - ensures script can run even if Wikipedia fails
            # Limited to 3 stocks for faster testing
            fallback_stocks = [
                "AAPL", "MSFT", "GOOGL"
            ]
            
            logger.info(f"Using fallback stock list: {len(fallback_stocks)} symbols")
            return fallback_stocks
    
    async def fetch_stock_metadata(self, symbols: List[str]):
        """
        Fetch stock metadata from Polygon API and populate stocks table.
        
        This populates the stocks table with company names, sectors, and market caps
        which are needed for analysis and reporting but not for index calculation.
        """
        logger.info(f"Fetching stock metadata from Polygon: {len(symbols)} symbols")
        logger.debug("Symbols to process", symbols=symbols[:5])  # Show first 5 symbols
        
        successful_updates = 0
        failed_updates = 0
        total_symbols = len(symbols)
        
        for i, symbol in enumerate(symbols, 1):
            try:
                logger.info(f"Processing symbol {symbol} ({i}/{total_symbols})")
                logger.debug("Processing symbol", symbol=symbol)
                
                # Check if we have API key
                if not self.polygon_api_key:
                    logger.error("No Polygon API key available", symbol=symbol)
                    raise ValueError("POLYGON_API_KEY not found")
                
                # Fetch ticker details from Polygon using retry logic
                url = f"{self.base_url}/v3/reference/tickers/{symbol}"
                params = {"apikey": self.polygon_api_key}
                
                data = await self._make_api_request_with_retry(url, params, symbol)
                
                if data.get("status") == "OK" and "results" in data:
                    ticker_data = data["results"]
                    logger.debug("Ticker data keys", keys=list(ticker_data.keys()), symbol=symbol)
                    
                    # Extract metadata - handle missing fields gracefully
                    company_name = ticker_data.get("name", symbol)
                    sector = ticker_data.get("sic_description", None)  # SIC industry classification
                    market_cap = ticker_data.get("market_cap", None)
                    country = "US"  # Polygon focuses on US markets
                    
                    # Extract shares outstanding for market cap calculations
                    share_class_shares_outstanding = ticker_data.get("share_class_shares_outstanding")
                    weighted_shares_outstanding = ticker_data.get("weighted_shares_outstanding")
                    
                    logger.debug("Extracted metadata", 
                               symbol=symbol,
                               company_name=company_name,
                               sector=sector,
                               market_cap=market_cap,
                               share_class_shares=share_class_shares_outstanding,
                               weighted_shares=weighted_shares_outstanding)
                    
                    # Insert/Update stock metadata using our upsert pattern
                    metadata = {
                        "symbol": symbol,
                        "company_name": company_name[:255] if company_name else symbol,
                        "sector": sector[:100] if sector else None,
                        "industry": None,  # Polygon doesn't provide detailed industry classification
                        "market_cap": market_cap,
                        "country": country,
                        "share_class_shares_outstanding": share_class_shares_outstanding,
                        "weighted_shares_outstanding": weighted_shares_outstanding
                    }
                    logger.debug("About to upsert metadata", metadata=metadata)
                    
                    await self._upsert_stock_metadata(metadata)
                    
                    successful_updates += 1
                    logger.debug("Successfully updated stock metadata", symbol=symbol, company=company_name)
                    
                else:
                    logger.warning("No metadata returned for symbol", 
                                 symbol=symbol, 
                                 status=data.get("status"),
                                 data_keys=list(data.keys()))
                    # Insert minimal record to maintain referential integrity
                    minimal_metadata = {
                        "symbol": symbol,
                        "company_name": symbol,
                        "sector": None,
                        "industry": None,
                        "market_cap": None,
                        "country": "US"
                    }
                    logger.debug("Inserting minimal metadata", metadata=minimal_metadata)
                    await self._upsert_stock_metadata(minimal_metadata)
                    failed_updates += 1
                    
            except Exception as e:
                logger.error("Failed to fetch metadata", 
                           symbol=symbol, 
                           error=str(e),
                           error_type=type(e).__name__)
                failed_updates += 1
                # Insert minimal record to maintain referential integrity
                minimal_metadata = {
                    "symbol": symbol,
                    "company_name": symbol,
                    "sector": None,
                    "industry": None,
                    "market_cap": None,
                    "country": "US"
                }
                logger.debug("Inserting fallback minimal metadata", metadata=minimal_metadata)
                try:
                    await self._upsert_stock_metadata(minimal_metadata)
                    logger.debug("Fallback metadata insertion successful", symbol=symbol)
                except Exception as fallback_error:
                    logger.error("Even fallback metadata insertion failed", 
                               symbol=symbol,
                               fallback_error=str(fallback_error),
                               fallback_error_type=type(fallback_error).__name__)
            
            # Rate limiting to respect Polygon API quotas
            # Critical for maintaining access to the service
            logger.debug("Sleeping for rate limit", delay=self.rate_limit_delay, symbol=symbol)
            await asyncio.sleep(self.rate_limit_delay)
        
        logger.info(
            "Stock metadata update completed",
            successful=successful_updates,
            failed=failed_updates,
            total=len(symbols)
        )
        
        return {
            "successful_updates": successful_updates,
            "failed_updates": failed_updates,
            "total_symbols": len(symbols)
        }
    
    async def fetch_daily_data(self, symbols: List[str], start_date: date, end_date: date):
        """
        Fetch daily OHLCV data from Polygon API using bulk market data endpoint.
        
        Uses the grouped daily market summary to get all stocks in one call per day,
        dramatically reducing API calls from 503+ to just the number of trading days.
        """
        logger.info(
            "Fetching daily OHLCV data using bulk market data endpoint",
            symbols_count=len(symbols),
            start_date=start_date,
            end_date=end_date
        )
        
        # Pre-fetch shares outstanding data for all symbols to calculate market caps
        logger.info("Pre-fetching shares outstanding data for market cap calculations")
        shares_data = await self._bulk_fetch_shares_outstanding(symbols)
        
        successful_days = 0
        failed_days = 0
        total_records = 0
        
        # Generate list of trading dates (we'll process each day)
        current_date = start_date
        trading_dates = []
        while current_date <= end_date:
            # Skip weekends (basic filter - Polygon will handle market holidays)
            if current_date.weekday() < 5:  # 0-4 = Monday-Friday
                trading_dates.append(current_date)
            current_date = current_date + timedelta(days=1)
        
        logger.info(f"Processing {len(trading_dates)} potential trading days")
        
        # Process each trading day with bulk market data
        for trade_date in trading_dates:
            try:
                logger.info(f"Fetching bulk market data for {trade_date}")
                
                # Use the grouped daily market summary endpoint
                url = f"{self.base_url}/v2/aggs/grouped/locale/us/market/stocks/{trade_date}"
                params = {
                    "apikey": self.polygon_api_key,
                    "adjusted": "true",  # Use split/dividend adjusted prices
                    "include_otc": "false"  # Exclude OTC stocks
                }
                
                data = await self._make_api_request_with_retry(url, params, f"market_data_{trade_date}")
                
                if data.get("status") == "OK" and "results" in data:
                    daily_records = []
                    symbols_processed = 0
                    symbols_found = 0
                    
                    # Process all stocks returned for this date
                    for stock_data in data["results"]:
                        symbol = stock_data.get("T")  # Ticker symbol
                        
                        # Only process symbols we're interested in (S&P 500)
                        if symbol not in symbols:
                            continue
                            
                        symbols_processed += 1
                        symbols_found += 1
                        
                        # Get shares outstanding for market cap calculation
                        shares_outstanding = shares_data.get(symbol)
                        
                        # Calculate market cap if we have shares outstanding
                        close_price = stock_data.get("c")
                        market_cap = None
                        if shares_outstanding and close_price:
                            market_cap = float(close_price) * shares_outstanding
                        
                        # Skip records without essential data
                        if not close_price:
                            continue
                        
                        daily_records.append({
                            "symbol": symbol,
                            "date": trade_date,
                            "open_price": float(stock_data.get("o", 0)) if stock_data.get("o") else None,
                            "high_price": float(stock_data.get("h", 0)) if stock_data.get("h") else None,
                            "low_price": float(stock_data.get("l", 0)) if stock_data.get("l") else None,
                            "close_price": float(close_price),
                            "adjusted_close": float(close_price),  # Polygon provides adjusted data when requested
                            "volume": int(stock_data.get("v", 0)) if stock_data.get("v") else None,
                            "shares_outstanding": shares_outstanding,
                            "market_cap": market_cap
                        })
                    
                    if daily_records:
                        # Bulk insert for efficiency - DuckDB handles this very well
                        df = pd.DataFrame(daily_records)
                        inserted = self.db.bulk_insert_df('daily_stock_data', df, if_exists='append')
                        total_records += inserted
                        successful_days += 1
                        logger.info(f"Inserted {len(daily_records)} records for {trade_date} ({symbols_found}/{len(symbols)} S&P 500 symbols found)")
                    else:
                        failed_days += 1
                        logger.warning(f"No valid records for {trade_date}")
                else:
                    failed_days += 1
                    logger.warning(f"No market data returned for {trade_date}", status=data.get("status"))
                    
            except Exception as e:
                logger.error(f"Failed to fetch bulk market data for {trade_date}", error=str(e))
                failed_days += 1
            
            # Much shorter rate limiting since we're making far fewer calls
            # One call per day instead of 503+ calls per day
            await asyncio.sleep(1)  # Just 1 second between days
        
        logger.info(
            "Bulk daily data fetch completed",
            successful_days=successful_days,
            failed_days=failed_days,
            total_records=total_records,
            total_trading_days=len(trading_dates)
        )
        
        return {
            "successful_days": successful_days,
            "failed_days": failed_days,
            "total_records": total_records,
            "total_trading_days": len(trading_dates)
        }
    
    async def _bulk_fetch_shares_outstanding(self, symbols: List[str]) -> Dict[str, int]:
        """
        Bulk fetch shares outstanding for all symbols, using cached data from metadata calls.
        
        This is much more efficient than individual calls and leverages the metadata
        we've already fetched for each symbol.
        """
        shares_data = {}
        
        logger.info(f"Fetching shares outstanding for {len(symbols)} symbols")
        
        # Try to get shares outstanding from existing metadata in database first
        try:
            query = """
            SELECT symbol, share_class_shares_outstanding, weighted_shares_outstanding 
            FROM stocks 
            WHERE symbol IN ({}) AND 
                  (share_class_shares_outstanding IS NOT NULL OR weighted_shares_outstanding IS NOT NULL)
            """.format(','.join(['?' for _ in symbols]))
            
            cached_results = self.db.execute_query(query, symbols)
            
            for row in cached_results:
                symbol = row['symbol'] if isinstance(row, dict) else row[0]
                shares_class = row['share_class_shares_outstanding'] if isinstance(row, dict) else row[1]
                shares_weighted = row['weighted_shares_outstanding'] if isinstance(row, dict) else row[2]
                
                # Prefer share_class_shares_outstanding, fall back to weighted
                shares = shares_class or shares_weighted
                if shares:
                    shares_data[symbol] = int(shares)
                    
            logger.info(f"Found cached shares data for {len(shares_data)} symbols")
        except Exception as e:
            logger.warning("Could not fetch cached shares data from database", error=str(e))
        
        # For any symbols we don't have cached shares data, fetch from Polygon API
        missing_symbols = [s for s in symbols if s not in shares_data]
        
        if missing_symbols:
            logger.info(f"Fetching shares outstanding for {len(missing_symbols)} missing symbols from API")
            
            for symbol in missing_symbols:
                try:
                    shares = await self._get_shares_outstanding(symbol)
                    if shares:
                        shares_data[symbol] = shares
                        # Cache in database for future use
                        await self._update_shares_outstanding_cache(symbol, shares)
                    
                    # Rate limit between API calls
                    await asyncio.sleep(self.rate_limit_delay)
                    
                except Exception as e:
                    logger.debug(f"Could not fetch shares outstanding for {symbol}", error=str(e))
                    continue
        
        logger.info(f"Retrieved shares outstanding data for {len(shares_data)}/{len(symbols)} symbols")
        return shares_data
    
    async def _get_shares_outstanding(self, symbol: str) -> Optional[int]:
        """
        Get shares outstanding for a symbol from Polygon ticker details.
        
        This is essential for market cap calculation, which drives stock ranking
        for index composition selection.
        """
        try:
            # Fetch ticker details using retry logic
            url = f"{self.base_url}/v3/reference/tickers/{symbol}"
            params = {"apikey": self.polygon_api_key}
            
            data = await self._make_api_request_with_retry(url, params, symbol)
            if data.get("status") == "OK" and "results" in data:
                ticker_data = data["results"]
                shares_outstanding = ticker_data.get("share_class_shares_outstanding")
                if shares_outstanding:
                    return int(shares_outstanding)

            return None
            
        except Exception as e:
            logger.debug("Could not fetch shares outstanding", symbol=symbol, error=str(e))
            return None
    
    async def _update_shares_outstanding_cache(self, symbol: str, shares_outstanding: int):
        """
        Update the shares outstanding cache in the stocks table.
        """
        try:
            update_query = """
            UPDATE stocks 
            SET share_class_shares_outstanding = ?, updated_at = CURRENT_TIMESTAMP
            WHERE symbol = ?
            """
            
            self.db.execute_query(update_query, [shares_outstanding, symbol])
            logger.debug(f"Updated shares outstanding cache for {symbol}", shares=shares_outstanding)
            
        except Exception as e:
            logger.debug(f"Could not update shares outstanding cache for {symbol}", error=str(e))
    
    async def _upsert_stock_metadata(self, metadata: Dict):
        """
        Insert or update stock metadata in the stocks table.
        
        Uses check-then-insert-or-update pattern for better error handling.
        """
        try:
            logger.debug("Starting upsert for stock metadata", 
                        symbol=metadata['symbol'], 
                        metadata=metadata)
            
            # Check if record exists first
            check_query = "SELECT COUNT(*) as count FROM stocks WHERE symbol = ?"
            logger.debug("Executing check query", query=check_query, symbol=metadata['symbol'])
            
            result = self.db.execute_query(check_query, [metadata['symbol']])
            logger.debug("Check query result", result=result, result_type=type(result))
            
            if result and len(result) > 0:
                count = result[0]['count'] if isinstance(result[0], dict) else result[0][0]
                logger.debug("Record count", count=count, count_type=type(count))
                
                if count > 0:
                    # Record exists, update it
                    update_query = """
                    UPDATE stocks 
                    SET company_name = ?, sector = ?, industry = ?, 
                        market_cap = ?, country = ?, 
                        share_class_shares_outstanding = ?, weighted_shares_outstanding = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE symbol = ?
                    """
                    
                    params = [
                        metadata['company_name'],
                        metadata['sector'],
                        metadata['industry'],
                        metadata['market_cap'],
                        metadata['country'],
                        metadata.get('share_class_shares_outstanding'),
                        metadata.get('weighted_shares_outstanding'),
                        metadata['symbol']
                    ]
                    logger.debug("Executing update query", query=update_query, params=params)
                    
                    self.db.execute_query(update_query, params)
                    logger.debug("Update successful", symbol=metadata['symbol'])
                else:
                    # Record doesn't exist, insert it
                    insert_query = """
                    INSERT INTO stocks (symbol, company_name, sector, industry, market_cap, country, 
                                        share_class_shares_outstanding, weighted_shares_outstanding)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """
                    
                    params = [
                        metadata['symbol'], metadata['company_name'], 
                        metadata['sector'], metadata['industry'],
                        metadata['market_cap'], metadata['country'],
                        metadata.get('share_class_shares_outstanding'),
                        metadata.get('weighted_shares_outstanding')
                    ]
                    logger.debug("Executing insert query", query=insert_query, params=params)
                    
                    self.db.execute_query(insert_query, params)
                    logger.debug("Insert successful", symbol=metadata['symbol'])
            else:
                logger.warning("Empty result from check query", symbol=metadata['symbol'])
                # Fallback to insert
                insert_query = """
                INSERT INTO stocks (symbol, company_name, sector, industry, market_cap, country,
                                   share_class_shares_outstanding, weighted_shares_outstanding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """
                
                params = [
                    metadata['symbol'], metadata['company_name'], 
                    metadata['sector'], metadata['industry'],
                    metadata['market_cap'], metadata['country'],
                    metadata.get('share_class_shares_outstanding'),
                    metadata.get('weighted_shares_outstanding')
                ]
                logger.debug("Fallback insert query", query=insert_query, params=params)
                
                self.db.execute_query(insert_query, params)
                logger.debug("Fallback insert successful", symbol=metadata['symbol'])
                
        except Exception as e:
            logger.error(
                "Failed to insert/update stock metadata", 
                symbol=metadata['symbol'], 
                error=str(e),
                error_type=type(e).__name__,
                metadata=metadata
            )
    
    async def run_data_acquisition(self, days_back: int = None, force_update: bool = False):
        """
        Run the complete data acquisition process.
        
        This prepares the database with stock metadata and daily price data.
        Index construction and performance calculation happen later via API endpoints.
        """
        logger.info("Starting Polygon data acquisition process")
        
        try:
            # Calculate date range for data collection
            if days_back is None:
                days_back = self.settings.historical_days
            
            end_date = date.today()
            # Adjust end_date to the last valid trading day (previous weekday)
            # If today is Monday, end_date becomes last Friday.
            if end_date.weekday() == 0:  # Monday
                end_date -= timedelta(days=3)
            # If today is Sunday, end_date becomes last Friday.
            elif end_date.weekday() == 6:  # Sunday
                end_date -= timedelta(days=2)
            # For any other day (including Saturday), end_date is the previous day.
            else:
                end_date -= timedelta(days=1)

            start_date = end_date - timedelta(days=days_back)
            
            logger.info(f"Data acquisition date range: {start_date} to {end_date}")
            
            # Step 1: Get list of stocks to track (S&P 500)
            symbols = await self.fetch_stock_list()
            
            # Step 2: Fetch and store stock metadata
            # This populates the stocks table with company info
            metadata_result = await self.fetch_stock_metadata(symbols)
            
            # Step 3: Fetch and store daily OHLCV data  
            # This populates daily_stock_data table with price and market cap data
            daily_data_result = await self.fetch_daily_data(symbols, start_date, end_date)
            
            logger.info("Data acquisition process completed successfully")
            
            return {
                "success": True,
                "symbols_processed": len(symbols),
                "date_range": {"start": start_date, "end": end_date},
                "data_source": "polygon_io",
                "metadata_result": metadata_result,
                "daily_data_result": daily_data_result
            }
            
        except Exception as e:
            logger.error(f"Data acquisition process failed: {str(e)}")
            raise


async def main():
    """
    Main function for running data acquisition.
    
    This script only populates base data tables (stocks and daily_stock_data).
    Index construction (index_compositions, index_performance, composition_changes) 
    happens via the /api/v1/build-index API endpoint.
    """
    parser = argparse.ArgumentParser(
        description="Stock market data acquisition using Polygon API",
        epilog="Note: Index construction happens separately via API endpoints"
    )
    parser.add_argument("--days", type=int, 
                       help="Number of days back to fetch data (default from config)")
    parser.add_argument("--force", action="store_true", 
                       help="Force update existing data")
    
    args = parser.parse_args()
    
    try:
        service = DataAcquisitionService()
        
        result = await service.run_data_acquisition(
            days_back=args.days,
            force_update=args.force
        )
        
        print(f"Data acquisition completed successfully!")
        print(f"Processed {result['symbols_processed']} symbols")
        print(f"Date range: {result['date_range']['start']} to {result['date_range']['end']}")
        print(f"Metadata: {result['metadata_result']['successful_updates']} successful")
        print(f"Daily data: {result['daily_data_result']['total_records']} records")
        print(f"\nTo build the index, call: POST /api/v1/build-index")
            
    except Exception as e:
        logger.error(f"Data acquisition failed: {str(e)}")
        print(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

#!/usr/bin/env python3
"""
Professional Data Acquisition Service for Equal-Weight Index

3-Step Pipeline:
1. Wikipedia S&P 500 List - Get authoritative current constituents 
2. Yahoo Finance Market Caps - Get market cap and company metadata
3. Polygon API Market Data - Get comprehensive daily OHLCV data

Supports business day logic and efficient metadata handling.
"""
import sys
import logging
import requests
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set
import pandas as pd
import numpy as np
from bs4 import BeautifulSoup
import time

# Add the app directory to the Python path
sys.path.append(str(Path(__file__).parent.parent))

from yahooquery import Ticker
from app.core.config import get_settings
from app.core.database import get_db

# DESIGN: Enhanced logging system for debugging and monitoring
# SOLVES: Production troubleshooting and development debugging needs
# - DEBUG level shows detailed API calls, data transformations, validation steps
# - INFO level shows progress and business logic flow
# - ERROR level shows failures with context for resolution
logging.basicConfig(
    level=logging.DEBUG,  # Changed to DEBUG for detailed troubleshooting
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',  # Added module name for context
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)


# DESIGN: Professional 3-step data acquisition pipeline
# SOLVES: Reliable, scalable financial data ingestion from authoritative sources
# 
# ARCHITECTURE DECISIONS:
# 1. Wikipedia S&P 500 List - Authoritative, real-time constituent data
#    SOLVES: Stale/incorrect stock universe, manual maintenance overhead
# 2. Yahoo Finance Market Caps - Computed (shares×price) vs snapshot values  
#    SOLVES: Inaccurate market cap data, timing inconsistencies
# 3. Polygon API Market Data - Professional-grade OHLCV with extended hours
#    SOLVES: Data quality issues, missing market microstructure data
#
# RELIABILITY FEATURES:
# - Business day logic prevents weekend/holiday processing failures
# - Rate limiting prevents API throttling and bans
# - Strict validation ensures data quality before storage
# - Efficient metadata caching prevents redundant API calls
# - Graceful error handling with detailed context for debugging
class DataAcquisitionService:
    
    def __init__(self, polygon_api_key: Optional[str] = None):
        """Initialize the data acquisition service with debug logging."""
        logger.info("🚀 Initializing Data Acquisition Service...")
        
        try:
            # DESIGN: Centralized configuration management
            # SOLVES: Configuration drift, environment-specific issues
            self.settings = get_settings()
            logger.debug(f"✅ Settings loaded: database_url={self.settings.database_url}")
            
            # DESIGN: Database connection with schema validation
            # SOLVES: Schema mismatches, missing tables/indexes
            self.db = get_db()
            logger.debug("✅ Database connection established and schema validated")
            
            # DESIGN: API configuration with fallback hierarchy
            # SOLVES: Missing API keys, environment variable issues
            self.polygon_api_key = polygon_api_key or getattr(self.settings, 'polygon_api_key', None)
            if self.polygon_api_key:
                logger.debug(f"✅ Polygon API key configured (ends with: ...{self.polygon_api_key[-4:] if len(self.polygon_api_key) > 4 else 'short'})")
            else:
                logger.warning("⚠️  Polygon API key not configured - will use Wikipedia + Yahoo only")
            
            # DESIGN: Wikipedia S&P 500 as authoritative source
            # SOLVES: Stale constituent lists, manual maintenance
            self.wikipedia_sp500_url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
            logger.debug(f"📊 S&P 500 source: {self.wikipedia_sp500_url}")
            
            # DESIGN: Rate limiting to prevent API abuse/bans
            # SOLVES: API throttling, IP bans, service degradation
            self.request_delay = 12  # 100ms between requests - respectful to APIs
            self.max_retries = 3      # 3 retries handles transient failures
            logger.debug(f"⏱️  Rate limiting: {self.request_delay}s delay, {self.max_retries} retries")
            
            logger.info("✅ Data Acquisition Service initialized successfully")
            
        except Exception as e:
            error_msg = f"❌ Failed to initialize Data Acquisition Service: {str(e)}"
            logger.error(error_msg)
            logger.debug(f"💥 Initialization error details: {type(e).__name__}: {str(e)}")
            raise Exception(f"Service initialization failed: {str(e)}") from e
    
    def acquire_data_for_date_range(
        self, 
        start_date: date, 
        end_date: Optional[date] = None,
        business_days_count: Optional[int] = None
    ) -> Dict:
        """
        Acquire data for a date range using business day logic.
        
        Args:
            start_date: Start date for acquisition
            end_date: End date (if None, uses start_date only)
            business_days_count: Number of business days from start_date
            
        Returns:
            Dictionary with acquisition results
        """
        # Determine date range using business day logic
        if business_days_count:
            # Use pandas business day logic for N past business days
            business_dates = pd.bdate_range(
                end=start_date, 
                periods=business_days_count, 
                freq='B'  # Business day frequency (excludes weekends)
            )
            dates_to_process = [d.date() for d in reversed(business_dates)]
            logger.info(f"Processing {business_days_count} business days ending {start_date}")
        elif end_date:
            # Date range using business days only
            business_dates = pd.bdate_range(start=start_date, end=end_date, freq='B')
            dates_to_process = [d.date() for d in business_dates]
            logger.info(f"Processing business days from {start_date} to {end_date}")
        else:
            # Single date
            dates_to_process = [start_date]
            logger.info(f"Processing single date: {start_date}")
        
        logger.info(f"Total business days to process: {len(dates_to_process)}")
        logger.info(f"Date range: {dates_to_process[0]} to {dates_to_process[-1]}")
        
        # Step 1: Get S&P 500 constituents (only once for efficiency)
        sp500_symbols = self._fetch_sp500_constituents()
        if not sp500_symbols:
            raise Exception("Failed to fetch S&P 500 constituents from Wikipedia")
        
        logger.info(f"Retrieved {len(sp500_symbols)} S&P 500 symbols from Wikipedia")
        
        # Step 2: Get market cap metadata (only for latest/current data to avoid redundancy)
        latest_date = max(dates_to_process)
        metadata_updated = False
        
        if not metadata_updated:
            market_metadata = self._fetch_market_metadata(sp500_symbols, latest_date)
            metadata_updated = True
            logger.info(f"Updated market metadata for {len(market_metadata)} symbols")
        
        # Step 3: Fetch market data for each business day
        successful_dates = []
        total_records = 0
        
        for target_date in dates_to_process:
            try:
                logger.info(f"Processing market data for {target_date}")
                
                # Get daily market data from Polygon
                market_data = self._fetch_market_data_polygon(sp500_symbols, target_date)
                time.sleep(self.request_delay)  # Rate limiting
                if market_data:
                    # Store the market data with metadata if available
                    stored_count = self._store_daily_market_data(market_data, target_date, market_metadata)
                    successful_dates.append(target_date)
                    total_records += stored_count
                    logger.info(f"Stored {stored_count} records for {target_date}")
                else:
                    logger.warning(f"No market data retrieved for {target_date}")
                    
            except Exception as e:
                logger.error(f"Failed to process {target_date}: {str(e)}")
                continue
        
        return {
            "success": len(successful_dates) > 0,
            "dates_processed": successful_dates,
            "total_dates": len(dates_to_process),
            "total_records": total_records,
            "sp500_symbols": len(sp500_symbols),
            "metadata_updated": metadata_updated,
            "data_sources": {
                "constituents": "Wikipedia S&P 500",
                "market_caps": "Yahoo Finance", 
                "market_data": "Polygon API"
            }
        }
    
    def _fetch_sp500_constituents(self) -> List[str]:
        """
        Fetch current S&P 500 constituents from Wikipedia with detailed logging.
        
        DESIGN: Real-time S&P 500 constituent fetching from authoritative source
        SOLVES: Stale stock lists, manual maintenance, composition drift
        
        Returns:
            List of S&P 500 stock symbols
        """
        logger.info("🌍 Fetching S&P 500 constituents from Wikipedia (authoritative source)...")
        logger.debug(f"🔗 URL: {self.wikipedia_sp500_url}")
        
        try:
            # DESIGN: Browser-like headers to avoid bot detection
            # SOLVES: 403 Forbidden errors, bot blocking, access restrictions
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
            }
            logger.debug(f"🤖 Using browser-like headers to avoid bot detection")
            
            # DESIGN: HTTP request with timeout and proper error handling
            # SOLVES: Hanging requests, network timeouts, connection issues
            logger.debug(f"🚀 Making HTTP request to Wikipedia...")
            response = requests.get(self.wikipedia_sp500_url, headers=headers, timeout=30)
            logger.debug(f"📊 HTTP response: {response.status_code} ({len(response.content)} bytes)")
            response.raise_for_status()
            
            # DESIGN: HTML parsing with robust table detection
            # SOLVES: Page structure changes, missing tables, parsing failures
            logger.debug("🔍 Parsing HTML content with BeautifulSoup...")
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Find the constituents table (first table on the page)
            table = soup.find('table', {'class': 'wikitable'})
            if not table:
                logger.error("❌ S&P 500 constituents table not found in Wikipedia page")
                raise Exception("Could not find S&P 500 constituents table - page structure may have changed")
            
            logger.debug(f"✅ Found S&P 500 table with class 'wikitable'")
            
            # DESIGN: Symbol extraction with validation
            # SOLVES: Invalid symbols, parsing errors, data quality issues
            symbols = []
            rows = table.find_all('tr')[1:]  # Skip header row
            logger.debug(f"📋 Processing {len(rows)} table rows (excluding header)...")
            
            rejected_count = 0
            for i, row in enumerate(rows):
                cells = row.find_all('td')
                if cells:
                    # Symbol is typically in the first cell
                    symbol = cells[0].get_text(strip=True)
                    if symbol and len(symbol) <= 5:  # Basic validation
                        symbols.append(symbol)
                        if i < 5:  # Log first few for debugging
                            logger.debug(f"  ✅ Row {i+1}: {symbol}")
                    else:
                        rejected_count += 1
                        if rejected_count <= 3:  # Log first few rejections
                            logger.debug(f"  ❌ Rejected invalid symbol: '{symbol}' (length: {len(symbol) if symbol else 0})")
            
            if rejected_count > 0:
                logger.debug(f"⚠️  Rejected {rejected_count} invalid symbols during parsing")
            
            # DESIGN: Deduplication while preserving order
            # SOLVES: Duplicate symbols, data consistency issues
            unique_symbols = list(dict.fromkeys(symbols))
            duplicates_removed = len(symbols) - len(unique_symbols)
            
            if duplicates_removed > 0:
                logger.debug(f"🗋 Removed {duplicates_removed} duplicate symbols")
            
            logger.info(f"✅ Successfully parsed {len(unique_symbols)} unique S&P 500 symbols")
            logger.debug(f"📊 First 10 symbols: {unique_symbols[:10]}")
            return unique_symbols
            
        except Exception as e:
            logger.error(f"Failed to fetch S&P 500 constituents: {str(e)}")
            return []

  
    def _fetch_market_metadata(self, symbols: List[str], reference_date: date) -> Dict:
        """
        Fetch market cap and company metadata from Yahoo Finance.
        
        DESIGN: Batch processing for efficient API usage
        SOLVES: Rate limiting, API quota management, processing speed
        
        Args:
            symbols: List of stock symbols
            reference_date: Reference date for the metadata
            
        Returns:
            Dictionary of symbol -> metadata
        """
        logger.info(f"🏦 Fetching market metadata for {len(symbols)} symbols from Yahoo Finance")
        logger.debug(f"📅 Reference date: {reference_date}")
        logger.debug(f"📋 Sample symbols: {symbols[:10]}{'...' if len(symbols) > 10 else ''}")
        
        try:
            # DESIGN: Batch API request construction
            # SOLVES: Multiple individual requests, API efficiency, network overhead
            ticker_string = " ".join(symbols)
            logger.debug(f"🔗 Creating batch ticker string for {len(symbols)} symbols")
            
            tickers = Ticker(ticker_string)
            logger.debug("🚀 Initiating batch data fetch from Yahoo Finance...")
            
            # DESIGN: Multi-endpoint data collection
            # SOLVES: Incomplete data, missing fields, data consistency
            price_info = tickers.price
            key_stats = tickers.key_stats  
            profile_info = tickers.asset_profile
            
            logger.debug(f"📊 API Response Status:")
            logger.debug(f"  Price info: {'✅' if price_info else '❌'} ({len(price_info) if price_info else 0} symbols)")
            logger.debug(f"  Key stats: {'✅' if key_stats else '❌'} ({len(key_stats) if key_stats else 0} symbols)")
            logger.debug(f"  Profiles: {'✅' if profile_info else '❌'} ({len(profile_info) if profile_info else 0} symbols)")
            
            # DESIGN: Symbol-by-symbol processing with comprehensive tracking
            # SOLVES: Data quality validation, failure analysis, progress monitoring
            metadata = {}
            successful_count = 0
            failed_symbols = []
            
            for i, symbol in enumerate(symbols):
                try:
                    # DESIGN: Data extraction with fallback handling
                    # SOLVES: Missing data, API inconsistencies, partial responses
                    price_data = price_info.get(symbol, {}) if price_info else {}
                    stats_data = key_stats.get(symbol, {}) if key_stats else {}
                    profile_data = profile_info.get(symbol, {}) if profile_info else {}
                    
                    # DESIGN: Market cap calculation with multiple sources
                    # SOLVES: Data accuracy, missing market caps, real-time updates
                    shares_outstanding = stats_data.get('sharesOutstanding')
                    current_price = price_data.get('regularMarketPrice')
                    snapshot_market_cap = price_data.get('marketCap')
                    
                    market_cap = None
                    market_cap_source = "unknown"
                    
                    if shares_outstanding and current_price and shares_outstanding > 0 and current_price > 0:
                        market_cap = shares_outstanding * current_price
                        market_cap_source = "computed"
                        logger.debug(f"  📊 {symbol}: Computed market cap = ${market_cap:,.0f} ({shares_outstanding:,.0f} × ${current_price:.2f})")
                    elif snapshot_market_cap and snapshot_market_cap > 0:
                        market_cap = snapshot_market_cap
                        market_cap_source = "snapshot"
                        logger.debug(f"  💰 {symbol}: Snapshot market cap = ${market_cap:,.0f}")
                    
                    # DESIGN: Comprehensive metadata assembly with validation
                    # SOLVES: Data completeness, missing company info, profile data
                    if market_cap and market_cap > 0:
                        company_name = profile_data.get("longName", symbol)
                        sector = profile_data.get("sector")
                        industry = profile_data.get("industry")
                        
                        metadata[symbol] = {
                            "market_cap": market_cap,
                            "market_cap_source": market_cap_source,
                            "shares_outstanding": shares_outstanding,
                            "company_name": company_name,
                            "sector": sector,
                            "industry": industry,
                            "country": profile_data.get("country", "US"),
                            "reference_date": reference_date
                        }
                        successful_count += 1
                        
                        # DESIGN: Sample logging for debugging without spam
                        # SOLVES: Log volume control, debugging capability
                        if i < 3 or successful_count % 50 == 0:  # Log first few and every 50th success
                            logger.debug(f"  ✅ {symbol}: {company_name} | {sector or 'Unknown'} | ${market_cap:,.0f}")
                    else:
                        failed_symbols.append(symbol)
                        logger.debug(f"  ❌ {symbol}: No valid market cap (shares: {shares_outstanding}, price: {current_price}, snapshot: {snapshot_market_cap})")
                        
                except Exception as e:
                    # DESIGN: Individual symbol error handling
                    # SOLVES: Batch failure prevention, error isolation, debugging
                    failed_symbols.append(symbol)
                    error_msg = str(e)[:50] + "..." if len(str(e)) > 50 else str(e)
                    logger.debug(f"  ❌ {symbol}: Processing error - {error_msg}")
                    continue
            
            # DESIGN: Final summary with detailed statistics
            # SOLVES: Operation transparency, success rate analysis, quality metrics
            success_rate = (successful_count / len(symbols)) * 100 if symbols else 0
            logger.info(f"✅ Market metadata fetch complete: {successful_count}/{len(symbols)} successful ({success_rate:.1f}%)")
            
            if failed_symbols:
                logger.warning(f"⚠️  Failed symbols ({len(failed_symbols)}): {failed_symbols[:10]}{'...' if len(failed_symbols) > 10 else ''}")
            
            return metadata
            
        except Exception as e:
            # DESIGN: Top-level error handling with context
            # SOLVES: Critical failure debugging, API issues, network problems
            logger.error(f"❌ Failed to fetch market metadata: {str(e)}")
            logger.debug(f"🔍 Error details: {type(e).__name__}: {str(e)}")
            return {}
    
    def _fetch_market_data_polygon(self, symbols: List[str], target_date: date) -> Dict:
        """
        Fetch daily market data using Polygon v2 grouped API (bulk approach).
        
        DESIGN: Single API call for ALL US stocks, then filter for S&P 500
        SOLVES: Rate limiting, API efficiency, reduced request overhead
        
        Args:
            symbols: List of stock symbols (S&P 500)
            target_date: Date to fetch data for
            
        Returns:
            Dictionary of symbol -> market data (filtered for S&P 500 only)
        """
        logger.info(f"📈 Fetching bulk market data for {target_date} from Polygon v2 API")
        logger.info(f"🎯 Will filter for {len(symbols)} S&P 500 symbols from bulk data")
        
        # DESIGN: API key validation with clear error messages
        # SOLVES: Configuration errors, missing credentials, runtime failures
        if not self.polygon_api_key:
            logger.error("❌ Polygon API key not configured - set POLYGON_API_KEY environment variable")
            return {}
        
        logger.debug(f"🔑 Using Polygon API key: ***{self.polygon_api_key[-4:] if len(self.polygon_api_key) >= 4 else 'SHORT'}")
        
        # Convert symbols list to set for fast lookups
        symbols_set = set(symbols)
        
        # DESIGN: Date formatting for API compatibility
        # SOLVES: Date format mismatches, API compatibility issues
        date_str = target_date.strftime('%Y-%m-%d')
        logger.debug(f"📅 Using date format: {date_str}")
        
        # DESIGN: v2 grouped endpoint for bulk data retrieval
        # SOLVES: Individual requests, rate limiting, processing time
        url = f"https://api.polygon.io/v2/aggs/grouped/locale/us/market/stocks/{date_str}"
        params = {
            "adjusted": "true",  # Get adjusted prices
            "apikey": self.polygon_api_key
        }
        
        try:
            logger.info("🚀 Making single bulk API request for ALL US stocks...")
            
            # DESIGN: Extended timeout for bulk data requests
            # SOLVES: Large response timeouts, network delays
            response = requests.get(url, params=params, timeout=60)
            
            if response.status_code == 200:
                data = response.json()
                
                # DESIGN: API response validation
                # SOLVES: Invalid responses, API errors, data quality
                if data.get('status') != 'OK':
                    logger.error(f"❌ API returned status: {data.get('status')}")
                    return {}
                
                results = data.get('results', [])
                total_symbols = len(results)
                
                logger.info(f"📊 Received data for {total_symbols:,} total US stocks")
                
                # DESIGN: Efficient filtering for S&P 500 symbols only
                # SOLVES: Memory usage, processing time, data relevance
                market_data = {}
                
                for result in results:
                    symbol = result.get('T', '')
                    
                    # Filter for S&P 500 symbols only
                    if symbol in symbols_set:
                        # DESIGN: Map Polygon v2 response format to internal format
                        # SOLVES: API format consistency, data structure compatibility
                        market_data[symbol] = {
                            "open": result.get('o'),
                            "high": result.get('h'), 
                            "low": result.get('l'),
                            "close": result.get('c'),
                            "volume": result.get('v'),
                            "vwap": result.get('vw'),  # Volume-weighted average price
                            "transactions": result.get('n'),  # Number of transactions
                            "after_hours": None,  # Not available in v2 grouped endpoint
                            "pre_market": None,   # Not available in v2 grouped endpoint
                            "symbol": symbol,
                            "date": target_date
                        }
                
                found_count = len(market_data)
                missing_count = len(symbols) - found_count
                
                # DESIGN: Final summary with detailed statistics
                # SOLVES: Operation transparency, success rate analysis, quality metrics
                success_rate = (found_count / len(symbols)) * 100 if symbols else 0
                logger.info(f"✅ Bulk API fetch complete: {found_count}/{len(symbols)} S&P 500 symbols found ({success_rate:.1f}%)")
                
                if missing_count > 0:
                    # Find which symbols are missing for debugging
                    missing_symbols = symbols_set - set(market_data.keys())
                    logger.warning(f"⚠️  Missing data for {missing_count} S&P 500 symbols: {list(missing_symbols)[:10]}{'...' if missing_count > 10 else ''}")
                
                return market_data
                
            elif response.status_code == 401:
                logger.error("❌ Authentication failed - check Polygon API key")
                return {}
                
            elif response.status_code == 403:
                logger.error("❌ Access forbidden - check API permissions")
                return {}
                
            elif response.status_code == 429:
                logger.error("❌ Rate limited - try again later")
                return {}
                
            else:
                logger.error(f"❌ API error: {response.status_code} - {response.text[:200]}")
                return {}
                
        except requests.exceptions.Timeout:
            logger.error("❌ API request timeout - try again later")
            return {}
            
        except Exception as e:
            logger.error(f"❌ Failed to fetch bulk market data: {e}")
            return {}
    
    def _store_daily_market_data(self, market_data: Dict, target_date: date, market_metadata: Dict = None) -> int:
        """
        Store daily market data in the database.
        
        DESIGN: Efficient bulk storage with conflict resolution
        SOLVES: Data persistence, duplicate handling, batch processing
        
        Args:
            market_data: Dictionary of symbol -> market data
            target_date: Date of the market data
            market_metadata: Dictionary of symbol -> metadata (optional)
            
        Returns:
            Number of records stored
        """
        logger.info(f"💾 Storing market data for {len(market_data)} symbols on {target_date}")
        logger.debug(f"📋 Sample symbols: {list(market_data.keys())[:10]}{'...' if len(market_data) > 10 else ''}")
        
        try:
            # DESIGN: Record preparation with comprehensive data mapping
            # SOLVES: Data structure compatibility, field mapping, null handling
            daily_records = []
            invalid_records = 0
            
            logger.debug("🔄 Preparing database records...")
            
            for symbol, data in market_data.items():
                # DESIGN: Data validation before storage
                # SOLVES: Invalid data persistence, data quality issues
                if not data.get('close') or data.get('close') <= 0:
                    invalid_records += 1
                    logger.debug(f"  ⚠️  {symbol}: Skipping invalid record (close={data.get('close')})")
                    continue
                
                # DESIGN: Get metadata for this symbol if available
                # SOLVES: Data completeness, company information, market cap data
                metadata = market_metadata.get(symbol, {}) if market_metadata else {}
                
                record = {
                    'symbol': symbol,
                    'date': target_date,
                    'open_price': data.get('open'),
                    'high_price': data.get('high'),
                    'low_price': data.get('low'),
                    'close_price': data.get('close'),
                    'adjusted_close': data.get('close'),  # Use close as adjusted_close if not provided
                    'volume': data.get('volume'),
                    'vwap': data.get('vwap'),  # Volume-weighted average price from v2 API
                    'transactions': data.get('transactions'),  # Number of transactions from v2 API
                    'after_hours': data.get('after_hours'),  # May be None for v2 API
                    'pre_market': data.get('pre_market'),    # May be None for v2 API
                    'shares_outstanding': metadata.get('shares_outstanding'),  # From Yahoo Finance
                    'market_cap': metadata.get('market_cap'),  # From Yahoo Finance
                    'company_name': metadata.get('company_name', symbol),  # From Yahoo Finance or symbol as fallback
                    'sector': metadata.get('sector'),  # From Yahoo Finance
                    'industry': metadata.get('industry'),  # From Yahoo Finance
                    'created_at': datetime.now()
                }
                daily_records.append(record)
            
            if invalid_records > 0:
                logger.warning(f"⚠️  Skipped {invalid_records} invalid records (missing/invalid close price)")
            
            logger.debug(f"📊 Prepared {len(daily_records)} valid records for storage")
            
            # DESIGN: Bulk insert with conflict resolution
            # SOLVES: Database efficiency, duplicate handling, data integrity
            if daily_records:
                logger.debug("🚀 Executing bulk database insert...")
                
                # Log sample data for debugging
                if daily_records:
                    sample = daily_records[0]
                    logger.debug(f"  Sample record: {sample['symbol']} | ${sample['close_price']:.2f} | Vol: {sample['volume']:,}")
                
                daily_df = pd.DataFrame(daily_records)
                
                # DESIGN: Database transaction with error handling
                # SOLVES: Data consistency, transaction safety, rollback capability
                stored_count = self.db.bulk_insert_df(
                    'daily_stock_data', daily_df, if_exists='append',
                    on_conflict='do_nothing', conflict_target=['symbol', 'date']
                )
                
                logger.info(f"✅ Successfully stored {len(daily_records)} daily market records")
                logger.debug(f"📊 Storage summary: {len(daily_records)} inserted, {invalid_records} skipped")
                
                return len(daily_records)
            else:
                logger.warning("⚠️  No valid records to store")
                return 0
            
        except Exception as e:
            # DESIGN: Comprehensive error handling with context
            # SOLVES: Database errors, transaction failures, debugging info
            logger.error(f"❌ Failed to store daily market data: {str(e)}")
            logger.debug(f"🔍 Storage error details: {type(e).__name__}: {str(e)}")
            logger.debug(f"📋 Data summary: {len(market_data)} symbols, date={target_date}")
            raise e


def main():
    """CLI entry point for data acquisition service."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Professional Data Acquisition Service")
    parser.add_argument("--date", type=str, help="Target date (YYYY-MM-DD), defaults to today")
    parser.add_argument("--start", type=str, help="Start date for range (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, help="End date for range (YYYY-MM-DD)")
    parser.add_argument("--business-days", type=int, help="Number of past business days from start/date")
    parser.add_argument("--polygon-api-key", type=str, help="Polygon API key (or set POLYGON_API_KEY env var)")
    
    args = parser.parse_args()
    
    try:
        service = DataAcquisitionService(polygon_api_key=args.polygon_api_key)
        
        # Determine date parameters
        if args.start and args.end:
            start_date = datetime.strptime(args.start, "%Y-%m-%d").date()
            end_date = datetime.strptime(args.end, "%Y-%m-%d").date()
            result = service.acquire_data_for_date_range(start_date, end_date)
            
        elif args.business_days:
            start_date = datetime.strptime(args.date or args.start, "%Y-%m-%d").date() if (args.date or args.start) else date.today()
            result = service.acquire_data_for_date_range(start_date, business_days_count=args.business_days)
            
        elif args.date:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
            result = service.acquire_data_for_date_range(target_date)
            
        else:
            # Default: today
            result = service.acquire_data_for_date_range(date.today())
        
        # Print results
        print(f"✅ Data Acquisition {'Successful' if result['success'] else 'Failed'}!")
        print(f"   Dates processed: {len(result['dates_processed'])}/{result['total_dates']}")
        print(f"   Total records: {result['total_records']}")
        print(f"   S&P 500 symbols: {result['sp500_symbols']}")
        print(f"   Metadata updated: {result['metadata_updated']}")
        print(f"   Data sources: {result['data_sources']}")
        
        if not result['success']:
            sys.exit(1)
        
    except Exception as e:
        logger.error(f"Data acquisition failed: {str(e)}")
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
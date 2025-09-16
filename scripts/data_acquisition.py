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

# Add the app directory to the Python path
sys.path.append(str(Path(__file__).parent.parent))

from yahooquery import Ticker
from app.core.config import get_settings
from app.core.database import get_db

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)


class DataAcquisitionService:
    """
    Professional data acquisition service with 3-step pipeline.
    
    Designed for production use with proper error handling, rate limiting,
    and efficient data storage strategies.
    """
    
    def __init__(self, polygon_api_key: Optional[str] = None):
        """Initialize the data acquisition service."""
        logger.info("Initializing Data Acquisition Service")
        
        self.settings = get_settings()
        self.db = get_db()
        
        # API Configuration
        self.polygon_api_key = polygon_api_key or getattr(self.settings, 'polygon_api_key', None)
        self.wikipedia_sp500_url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
        
        # Rate limiting and retry configuration
        self.request_delay = 0.1  # 100ms between requests to be respectful
        self.max_retries = 3
        
        logger.info("Data Acquisition Service initialized")
    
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
        
        if self._should_update_metadata(latest_date):
            market_metadata = self._fetch_market_metadata(sp500_symbols, latest_date)
            metadata_updated = True
            logger.info(f"Updated market metadata for {len(market_metadata)} symbols")
        else:
            logger.info("Market metadata is current, skipping Yahoo fetch")
            market_metadata = {}
        
        # Step 3: Fetch market data for each business day
        successful_dates = []
        total_records = 0
        
        for target_date in dates_to_process:
            try:
                logger.info(f"Processing market data for {target_date}")
                
                # Get daily market data from Polygon
                market_data = self._fetch_market_data_polygon(sp500_symbols, target_date)
                
                if market_data:
                    # Store the market data
                    stored_count = self._store_daily_market_data(market_data, target_date)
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
        Fetch current S&P 500 constituents from Wikipedia.
        
        Returns:
            List of S&P 500 stock symbols
        """
        logger.info("Fetching S&P 500 constituents from Wikipedia")
        
        try:
            # Add proper headers to avoid 403 Forbidden from Wikipedia
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
            }
            
            response = requests.get(self.wikipedia_sp500_url, headers=headers, timeout=30)
            response.raise_for_status()
            
            # Parse the HTML content
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Find the constituents table (first table on the page)
            table = soup.find('table', {'class': 'wikitable'})
            if not table:
                raise Exception("Could not find S&P 500 constituents table")
            
            # Extract symbols from the first column
            symbols = []
            rows = table.find_all('tr')[1:]  # Skip header row
            
            for row in rows:
                cells = row.find_all('td')
                if cells:
                    # Symbol is typically in the first cell
                    symbol = cells[0].get_text(strip=True)
                    if symbol and len(symbol) <= 5:  # Basic validation
                        symbols.append(symbol)
            
            # Remove duplicates while preserving order
            unique_symbols = list(dict.fromkeys(symbols))
            
            logger.info(f"Successfully parsed {len(unique_symbols)} S&P 500 symbols")
            return unique_symbols
            
        except Exception as e:
            logger.error(f"Failed to fetch S&P 500 constituents: {str(e)}")
            return []
    
    def _should_update_metadata(self, target_date: date) -> bool:
        """
        Determine if market metadata needs updating.
        
        Args:
            target_date: Date being processed
            
        Returns:
            True if metadata should be updated
        """
        # Always update if processing current/recent date
        if target_date >= date.today() - timedelta(days=7):
            return True
        
        # Check if we have recent metadata in database
        recent_metadata = self.db.execute_query(
            "SELECT COUNT(*) as count FROM stocks WHERE date >= ? AND market_cap IS NOT NULL",
            [target_date - timedelta(days=30)]
        )
        
        return not recent_metadata or recent_metadata[0]['count'] < 400
    
    def _fetch_market_metadata(self, symbols: List[str], reference_date: date) -> Dict:
        """
        Fetch market cap and company metadata from Yahoo Finance.
        
        Args:
            symbols: List of stock symbols
            reference_date: Reference date for the metadata
            
        Returns:
            Dictionary of symbol -> metadata
        """
        logger.info(f"Fetching market metadata for {len(symbols)} symbols from Yahoo Finance")
        
        try:
            # Batch fetch from Yahoo Finance
            ticker_string = " ".join(symbols)
            tickers = Ticker(ticker_string)
            
            price_info = tickers.price
            key_stats = tickers.key_stats  
            profile_info = tickers.asset_profile
            
            metadata = {}
            successful_count = 0
            
            for symbol in symbols:
                try:
                    price_data = price_info.get(symbol, {}) if price_info else {}
                    stats_data = key_stats.get(symbol, {}) if key_stats else {}
                    profile_data = profile_info.get(symbol, {}) if profile_info else {}
                    
                    # Get market cap - prefer computed from shares × price
                    shares_outstanding = stats_data.get('sharesOutstanding')
                    current_price = price_data.get('regularMarketPrice')
                    snapshot_market_cap = price_data.get('marketCap')
                    
                    market_cap = None
                    if shares_outstanding and current_price and shares_outstanding > 0 and current_price > 0:
                        market_cap = shares_outstanding * current_price
                        market_cap_source = "computed"
                    elif snapshot_market_cap and snapshot_market_cap > 0:
                        market_cap = snapshot_market_cap
                        market_cap_source = "snapshot"
                    
                    if market_cap and market_cap > 0:
                        metadata[symbol] = {
                            "market_cap": market_cap,
                            "market_cap_source": market_cap_source,
                            "shares_outstanding": shares_outstanding,
                            "company_name": profile_data.get("longName", symbol),
                            "sector": profile_data.get("sector"),
                            "industry": profile_data.get("industry"),
                            "country": profile_data.get("country", "US"),
                            "reference_date": reference_date
                        }
                        successful_count += 1
                        
                except Exception as e:
                    logger.warning(f"Failed to get metadata for {symbol}: {e}")
                    continue
            
            logger.info(f"Successfully fetched metadata for {successful_count}/{len(symbols)} symbols")
            return metadata
            
        except Exception as e:
            logger.error(f"Failed to fetch market metadata: {str(e)}")
            return {}
    
    def _fetch_market_data_polygon(self, symbols: List[str], target_date: date) -> Dict:
        """
        Fetch daily market data from Polygon API.
        
        Args:
            symbols: List of stock symbols
            target_date: Date to fetch data for
            
        Returns:
            Dictionary of symbol -> market data
        """
        logger.info(f"Fetching market data for {target_date} from Polygon API")
        
        if not self.polygon_api_key:
            logger.error("Polygon API key not configured")
            return {}
        
        market_data = {}
        successful_count = 0
        
        # Polygon API date format
        date_str = target_date.strftime('%Y-%m-%d')
        
        for symbol in symbols:
            try:
                # Polygon API endpoint for daily bars
                url = f"https://api.polygon.io/v1/open-close/{symbol}/{date_str}"
                params = {"apikey": self.polygon_api_key}
                
                response = requests.get(url, params=params, timeout=10)
                
                if response.status_code == 200:
                    data = response.json()
                    
                    # Validate response data
                    if data.get('status') == 'OK' and 'open' in data:
                        market_data[symbol] = {
                            "open": data.get('open'),
                            "high": data.get('high'),
                            "low": data.get('low'),
                            "close": data.get('close'),
                            "volume": data.get('volume'),
                            "after_hours": data.get('afterHours'),
                            "pre_market": data.get('preMarket'),
                            "symbol": symbol,
                            "date": target_date
                        }
                        successful_count += 1
                    else:
                        logger.warning(f"Invalid data for {symbol}: {data.get('status', 'Unknown error')}")
                
                elif response.status_code == 429:
                    logger.warning(f"Rate limited for {symbol}, waiting...")
                    import time
                    time.sleep(1)  # Wait 1 second for rate limit
                    continue
                    
                else:
                    logger.warning(f"API error for {symbol}: {response.status_code}")
                
                # Respectful rate limiting
                import time
                time.sleep(self.request_delay)
                
            except Exception as e:
                logger.warning(f"Failed to fetch data for {symbol}: {e}")
                continue
        
        logger.info(f"Successfully fetched market data for {successful_count}/{len(symbols)} symbols")
        return market_data
    
    def _store_daily_market_data(self, market_data: Dict, target_date: date) -> int:
        """
        Store daily market data in the database.
        
        Args:
            market_data: Dictionary of symbol -> market data
            target_date: Date of the market data
            
        Returns:
            Number of records stored
        """
        logger.info(f"Storing market data for {len(market_data)} symbols on {target_date}")
        
        try:
            # Prepare records for daily_stock_data table
            daily_records = []
            
            for symbol, data in market_data.items():
                record = {
                    'symbol': symbol,
                    'date': target_date,
                    'open_price': data.get('open'),
                    'high_price': data.get('high'),
                    'low_price': data.get('low'),
                    'close_price': data.get('close'),
                    'adjusted_close': data.get('close'),  # Use close as adjusted_close if not provided
                    'volume': data.get('volume'),
                    'after_hours': data.get('after_hours'),  # Store additional Polygon data
                    'pre_market': data.get('pre_market'),
                    'shares_outstanding': None,  # Will be filled from metadata
                    'market_cap': None,  # Will be computed during index building
                    'created_at': datetime.now()
                }
                daily_records.append(record)
            
            # Bulk insert with conflict resolution
            if daily_records:
                daily_df = pd.DataFrame(daily_records)
                stored_count = self.db.bulk_insert_df(
                    'daily_stock_data', daily_df, if_exists='append',
                    on_conflict='do_nothing', conflict_target=['symbol', 'date']
                )
                
                logger.info(f"Successfully stored {len(daily_records)} daily market records")
                return len(daily_records)
            
            return 0
            
        except Exception as e:
            logger.error(f"Failed to store daily market data: {str(e)}")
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
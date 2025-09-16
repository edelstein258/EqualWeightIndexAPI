#!/usr/bin/env python3
"""
FAST data acquisition using Polygon bulk market data API.
Uses /v2/aggs/grouped/locale/us/market/stocks/{date} for ~95% speed improvement.

Instead of 503+ API calls per day (taking ~1.7 hours), this makes only 1 call per day.
For 30 days of data: ~22 API calls instead of ~15,090 calls!
"""
import asyncio
import requests
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
import logging
import time
import json
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry
import ssl

# Add app directory to path
sys.path.append(str(Path(__file__).parent))

import pandas as pd
from app.core.config import get_settings
from app.core.database import get_db

# Simple logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class FastDataAcquisition:
    """Fast bulk data acquisition using grouped market data endpoint"""
    
    def __init__(self):
        logger.info("🚀 Initializing Fast Data Acquisition")
        self.settings = get_settings()
        self.db = get_db()
        self.api_key = getattr(self.settings, 'polygon_api_key', None)
        self.base_url = "https://api.polygon.io"
        
        if not self.api_key:
            raise ValueError("POLYGON_API_KEY required")
        
        # Configure requests session with proper SSL and retry settings
        self.session = self._create_session()
        
        logger.info(f"✅ Ready - API key: {self.api_key[:8]}...")
    
    def _create_session(self):
        """Create a requests session with proper SSL configuration and retry strategy"""
        session = requests.Session()
        
        # Configure retry strategy
        retry_strategy = Retry(
            total=3,
            backoff_factor=2,  # Wait 2, 4, 8 seconds between retries
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS"]
        )
        
        # Mount adapter with retry strategy
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        
        # Configure SSL and timeouts
        session.verify = True  # Enable SSL verification
        session.timeout = (10, 30)  # Connection timeout, read timeout
        
        # Set headers
        session.headers.update({
            'User-Agent': 'EqualWeightIndexAPI/1.0',
            'Accept': 'application/json',
            'Connection': 'keep-alive'
        })
        
        return session
    
    async def get_sp500_symbols(self):
        """Get S&P 500 symbols with market cap estimates from SlickCharts"""
        logger.info("📋 Fetching S&P 500 list with market caps from SlickCharts...")
        
        stock_data = {}
        symbols = set()
        
        try:
            # Fetch from SlickCharts - the most up-to-date S&P 500 data
            slick_url = 'https://www.slickcharts.com/sp500'
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            response = self.session.get(slick_url, headers=headers, timeout=(10, 30))
            response.raise_for_status()
            
            # Parse the HTML table from SlickCharts using StringIO to avoid FutureWarning
            from io import StringIO
            tables = pd.read_html(StringIO(response.text))
            sp500_df = tables[0]  # The main S&P 500 table
            
            logger.info(f"Found table with {len(sp500_df)} rows from SlickCharts")
            
            # Extract symbols and calculate market caps
            for _, row in sp500_df.iterrows():
                try:
                    symbol = str(row.get('Symbol', '')).strip()
                    weight_str = str(row.get('Weight', '0%')).strip()
                    price_str = str(row.get('Price', '0')).strip()
                    
                    if not symbol or symbol == 'nan':
                        continue
                        
                    symbols.add(symbol)
                    
                    # Parse weight and price to calculate market cap approximation
                    try:
                        # Weight is percentage of total S&P 500
                        weight_pct = float(weight_str.replace('%', '').replace(',', ''))
                        
                        # Clean price string - remove HTML entities, currency symbols, and commas
                        clean_price = price_str.replace('$', '').replace(',', '').replace('&nbsp;', '').strip()
                        # Extract only digits and decimal point
                        clean_price = ''.join(c for c in clean_price if c.isdigit() or c == '.')
                        price = float(clean_price) if clean_price else 100.0
                        
                        # Approximate market cap using S&P 500 total market cap (~45 trillion)
                        # Market cap = (weight% / 100) * total_market_cap
                        estimated_market_cap = (weight_pct / 100.0) * 45e12  # 45 trillion USD
                        
                        stock_data[symbol] = {
                            'market_cap': estimated_market_cap,
                            'price': price,
                            'weight': weight_pct
                        }
                        
                    except (ValueError, TypeError):
                        # If we can't parse the data, still include the symbol
                        stock_data[symbol] = {'market_cap': 1e9}  # Default 1B market cap
                        
                except Exception as e:
                    logger.debug(f"Error parsing row: {e}")
                    continue
                    
            logger.info(f"Successfully parsed {len(symbols)} symbols with market cap data for {len(stock_data)}")
            
        except Exception as e:
            logger.warning(f"Could not fetch SlickCharts data: {e}")
            
            # Fallback to Wikipedia if SlickCharts fails
            try:
                logger.info("Falling back to Wikipedia S&P 500 list...")
                wiki_url = 'https://en.wikipedia.org/wiki/List_of_S%26P_500_companies'
                response = self.session.get(wiki_url, timeout=(10, 30))
                response.raise_for_status()
                
                tables = pd.read_html(response.text)
                wiki_symbols = set(tables[0]['Symbol'].tolist())
                symbols = symbols | wiki_symbols
                
                # Add basic market cap estimates for Wikipedia symbols
                for symbol in wiki_symbols:
                    if symbol not in stock_data:
                        stock_data[symbol] = {'market_cap': 10e9}  # Default 10B market cap
                        
                logger.info(f"Added {len(wiki_symbols)} symbols from Wikipedia fallback")
                
            except Exception as wiki_error:
                logger.error(f"Both SlickCharts and Wikipedia failed: {wiki_error}")
                
                # Final fallback - use a basic set of major S&P 500 stocks
                fallback_symbols = {
                    'NVDA', 'MSFT', 'AAPL', 'AMZN', 'META', 'GOOGL', 'GOOG', 'TSLA', 'AVGO', 'BRK.B',
                    'JPM', 'WMT', 'V', 'UNH', 'XOM', 'MA', 'HD', 'PG', 'JNJ', 'ABBV',
                    'BAC', 'CVX', 'KO', 'MRK', 'PEP', 'COST', 'LLY', 'TMO', 'DIS', 'CSCO',
                    'ABT', 'WFC', 'DHR', 'VZ', 'PFE', 'NEE', 'CRM', 'ACN', 'TXN', 'LIN',
                    'BMY', 'PM', 'QCOM', 'SPGI', 'T', 'HON', 'UPS', 'LOW', 'AMGN', 'GS'
                }
                
                symbols = fallback_symbols
                for symbol in fallback_symbols:
                    stock_data[symbol] = {'market_cap': 100e9}  # Default 100B market cap
                    
                logger.warning(f"Using fallback list of {len(fallback_symbols)} major S&P 500 stocks")
        
        logger.info(f"✅ Got {len(symbols)} S&P 500 symbols with market caps for {len(stock_data)}")
        return symbols, stock_data
    
    async def upsert_stocks_metadata(self, trade_date: date, stock_market_data: dict):
        """Upsert stocks metadata for a specific date"""
        logger.info(f"📋 Upserting stocks metadata for {trade_date}")
        
        # Prepare stocks metadata records
        stocks_records = []
        rank = 1
        
        # Sort stocks by market cap (descending) to assign proper ranks
        sorted_stocks = sorted(stock_market_data.items(), key=lambda x: x[1].get('market_cap', 0), reverse=True)
        
        for symbol, data in sorted_stocks:
            market_cap = data.get('market_cap', 0)
            weight = data.get('weight', 0)
            
            # Calculate shares outstanding from market cap and price if available
            price = data.get('price', 0)
            shares_outstanding = int(market_cap / price) if price > 0 else None
            
            stocks_record = {
                'symbol': symbol,
                'date': trade_date,
                'company_name': None,  # Will be populated later if needed
                'sector': None,
                'industry': None,
                'market_cap': market_cap,
                'shares_outstanding': shares_outstanding,
                'sp500_weight': weight,
                'sp500_rank': rank,
                'country': 'US',
                'created_at': datetime.now()
            }
            stocks_records.append(stocks_record)
            rank += 1
        
        if stocks_records:
            # Upsert stocks metadata
            stocks_df = pd.DataFrame(stocks_records)
            try:
                inserted = self.db.bulk_insert_df(
                    'stocks',
                    stocks_df,
                    if_exists='append',
                    on_conflict='do_update',
                    conflict_target=['symbol', 'date']
                )
                logger.info(f"✅ Upserted {inserted} stocks metadata records for {trade_date}")
            except Exception as e:
                logger.error(f"Failed to upsert stocks metadata for {trade_date}: {e}")
                raise
    
    async def fetch_bulk_data(self, start_date: date, end_date: date, symbols: set, market_cap_data: dict = None):
        """Fetch bulk market data for date range"""
        logger.info(f"📊 Fetching bulk market data: {start_date} to {end_date}")
        
        # Generate trading dates (skip weekends)
        trading_dates = []
        current_date = start_date
        while current_date <= end_date:
            if current_date.weekday() < 5:  # Monday-Friday
                trading_dates.append(current_date)
            current_date += timedelta(days=1)
        
        # Check which dates already have data to optimize processing
        try:
            existing_dates_query = f"""
                SELECT DISTINCT date 
                FROM daily_stock_data 
                WHERE date BETWEEN '{start_date.isoformat()}' AND '{end_date.isoformat()}'
            """
            existing_dates_result = self.db.execute_query(existing_dates_query)
            existing_dates = {row['date'] for row in existing_dates_result}
            logger.info(f"Found {len(existing_dates)} existing dates in database")
        except Exception as e:
            logger.warning(f"Could not check existing dates: {e}")
            existing_dates = set()
        
        logger.info(f"📅 Processing {len(trading_dates)} trading days")
        
        total_records = 0
        successful_days = 0
        
        for i, trade_date in enumerate(trading_dates, 1):
            try:
                logger.info(f"🔄 Day {i}/{len(trading_dates)}: {trade_date}")
                
                # For historical dates, use current market data if available
                # Only fetch fresh SlickCharts data for recent dates (within last 7 days)
                today = date.today()
                days_ago = (today - trade_date).days
                
                current_market_data = market_cap_data
                if days_ago > 7 and market_cap_data:
                    # Use current market data for historical dates (composition might be different but market caps are reasonable approximations)
                    logger.info(f"Using current market data for historical date {trade_date} ({days_ago} days ago)")
                elif days_ago <= 7:
                    # For recent dates, the market data should be current
                    logger.info(f"Using current SlickCharts market data for recent date {trade_date}")
                
                # Upsert stocks metadata for this date first
                if current_market_data:
                    await self.upsert_stocks_metadata(trade_date, current_market_data)
                
                # Make bulk API request with retry logic
                url = f"{self.base_url}/v2/aggs/grouped/locale/us/market/stocks/{trade_date}"
                params = {
                    "apikey": self.api_key,
                    "adjusted": "true",
                    "include_otc": "false"
                }
                
                data = await self._make_api_request(url, params, trade_date)
                if data is None:
                    continue
                
                if data.get("status") != "OK":
                    logger.warning(f"⚠️  No data for {trade_date}: {data.get('status')}")
                    continue
                
                # Process results
                daily_records = []
                symbols_found = 0
                
                for stock_data in data.get('results', []):
                    symbol = stock_data.get('T')
                    
                    # Only process S&P 500 symbols
                    if symbol not in symbols:
                        continue
                    
                    symbols_found += 1
                    close_price = stock_data.get('c')
                    
                    if not close_price or close_price <= 0:
                        continue
                    
                    volume = stock_data.get('v', 0)
                    
                    # Use SlickCharts market cap data if available, otherwise estimate from Polygon data
                    if current_market_data and symbol in current_market_data:
                        market_cap = current_market_data[symbol]['market_cap']
                        logger.debug(f"Using SlickCharts market cap for {symbol}: ${market_cap/1e9:.2f}B")
                    else:
                        # Fallback: estimate from price and volume or use a default
                        if volume and volume > 0:
                            # Very rough estimate: assume shares outstanding = market cap / price
                            estimated_shares = volume * 1000  # Rough multiplier based on typical volume patterns
                            market_cap = float(close_price) * estimated_shares
                        else:
                            # Default small market cap for unknown stocks
                            market_cap = float(close_price) * 1000000  # 1M shares default
                        logger.debug(f"Estimated market cap for {symbol}: ${market_cap/1e9:.2f}B (price: ${close_price}, volume: {volume})")
                    
                    daily_records.append({
                        'symbol': symbol,
                        'date': trade_date,
                        'open_price': stock_data.get('o'),
                        'high_price': stock_data.get('h'), 
                        'low_price': stock_data.get('l'),
                        'close_price': float(close_price),
                        'adjusted_close': float(close_price),
                        'volume': int(volume) if volume else None,
                        'shares_outstanding': None,  # Will be calculated later
                        'market_cap': market_cap,  # Real market cap from TradingView or estimate
                        'created_at': datetime.now()  # Current timestamp
                    })
                
                # Bulk insert to database with conflict handling
                if daily_records:
                    df = pd.DataFrame(daily_records)
                    try:
                        # Use upsert to handle duplicate keys
                        inserted = self.db.bulk_insert_df(
                            'daily_stock_data', 
                            df, 
                            if_exists='append',
                            on_conflict='do_update',
                            conflict_target=['symbol', 'date']
                        )
                        total_records += inserted
                        successful_days += 1
                        
                        date_status = "(updated)" if trade_date in existing_dates else "(new)"
                        logger.info(f"✅ {trade_date} {date_status}: {len(daily_records)} records ({symbols_found} S&P 500 symbols)")
                    except Exception as insert_error:
                        logger.error(f"Failed to insert data for {trade_date}: {insert_error}")
                        # Continue processing other dates
                        continue
                else:
                    logger.warning(f"⚠️  No records for {trade_date}")
                
                # Longer delay to respect API rate limits
                await asyncio.sleep(12.0)  # Increased delay for rate limiting
                
            except Exception as e:
                logger.error(f"❌ Error processing {trade_date}: {e}")
                continue
        
        logger.info(f"🎉 COMPLETED: {successful_days} successful days, {total_records} total records")
        
        return {
            "successful_days": successful_days,
            "total_records": total_records,
            "total_trading_days": len(trading_dates)
        }
    
    async def _make_api_request(self, url, params, trade_date, max_retries=3):
        """Make API request with proper error handling and rate limiting"""
        for attempt in range(max_retries):
            try:
                response = self.session.get(url, params=params, timeout=(10, 60))
                
                if response.status_code == 403:
                    logger.warning(f"⚠️  Date {trade_date} not available (403) - skipping")
                    return None
                
                if response.status_code == 429:
                    # Rate limit hit - exponential backoff
                    wait_time = (2 ** attempt) * 5  # 5, 10, 20 seconds
                    logger.warning(f"⚠️  Rate limit hit for {trade_date}, waiting {wait_time}s (attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(wait_time)
                    continue
                
                response.raise_for_status()
                data = response.json()
                
                if data.get("status") != "OK":
                    logger.warning(f"⚠️  No data for {trade_date}: {data.get('status')}")
                    return None
                
                return data
                
            except requests.exceptions.SSLError as e:
                logger.error(f"SSL error for {trade_date} (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    logger.error(f"Failed to fetch data for {trade_date} after {max_retries} attempts")
                    return None
                    
            except requests.exceptions.ConnectionError as e:
                logger.error(f"Connection error for {trade_date} (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    logger.error(f"Failed to connect for {trade_date} after {max_retries} attempts")
                    return None
                    
            except requests.exceptions.Timeout as e:
                logger.error(f"Timeout error for {trade_date} (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    logger.error(f"Request timed out for {trade_date} after {max_retries} attempts")
                    return None
                    
            except Exception as e:
                logger.error(f"Unexpected error for {trade_date} (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    logger.error(f"Failed to fetch data for {trade_date} after {max_retries} attempts")
                    return None
        
        return None

async def main():
    """Main function"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Fast bulk data acquisition')
    parser.add_argument('--days', type=int, default=5, help='Days of data to fetch')
    args = parser.parse_args()
    
    service = FastDataAcquisition()
    
    # Calculate date range
    end_date = date.today() - timedelta(days=1)  # Yesterday
    while end_date.weekday() >= 5:  # Skip to weekday
        end_date -= timedelta(days=1)
    start_date = end_date - timedelta(days=args.days)
    
    logger.info(f"🎯 Fetching {args.days} days: {start_date} to {end_date}")
    
    # Get S&P 500 symbols and market cap data
    symbols, stock_market_data = await service.get_sp500_symbols()
    
    # Fetch bulk data  
    result = await service.fetch_bulk_data(start_date, end_date, symbols, stock_market_data)
    
    logger.info(f"🏁 DONE! Summary: {result}")

if __name__ == "__main__":
    asyncio.run(main())
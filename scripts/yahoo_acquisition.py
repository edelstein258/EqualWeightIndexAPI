#!/usr/bin/env python3
"""
Yahoo Finance data acquisition service using yahooquery.
Fetches real market cap data directly from Yahoo Finance for S&P 500 stocks.
"""
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

# Add the app directory to the Python path
sys.path.append(str(Path(__file__).parent.parent))

import pandas as pd
from yahooquery import Ticker
from app.core.config import get_settings
from app.core.database import get_db

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)


class YahooFinanceAcquisitionService:
    """Yahoo Finance data acquisition service with real market caps."""
    
    def __init__(self):
        logger.info("Initializing Yahoo Finance acquisition service")
        
        self.settings = get_settings()
        self.db = get_db()
        
        # S&P 500 stock symbols - comprehensive list with duplicates removed
        raw_symbols = [
            "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "BRK.B", "TSLA", "V", "UNH",
            "JNJ", "WMT", "JPM", "MA", "PG", "HD", "CVX", "MRK", "ABBV", "PEP",
            "KO", "AVGO", "PFE", "COST", "TMO", "BAC", "NFLX", "CRM", "ACN", "LIN",
            "CSCO", "XOM", "ABT", "WFC", "DIS", "VZ", "ADBE", "NKE", "COP", "TXN",
            "DHR", "RTX", "QCOM", "NEE", "PM", "T", "MDT", "UNP", "HON", "ORCL",
            "LOW", "MS", "IBM", "AMGN", "SPGI", "CAT", "UPS", "GS", "GE", "AMD",
            "BLK", "CVS", "ISRG", "BKNG", "ANTM", "AXP", "DE", "TJX", "SCHW", "PLD",
            "ADP", "LRCX", "ADI", "SYK", "MDLZ", "C", "GILD", "MU", "CB", "SO",
            "TGT", "CI", "DUK", "BSX", "MO", "ZTS", "EQIX", "ITW", "BDX", "NOC",
            "ICE", "SHW", "PNC", "APH", "CL", "AON", "USB", "WM", "HUM", "COF",
            # Additional symbols for comprehensive coverage
            "MSCI", "ECL", "NSC", "MMC", "FCX", "PSA", "EL", "GM", "F", "EMR",
            "ATVI", "GPN", "FISV", "MCO", "CMG", "TFC", "AEP", "EW", "ROP", "MAR",
            "AFL", "JCI", "ALL", "AIG", "PRU", "MET", "TRV", "HLT", "PSX", "VLO",
            "KMB", "SYY", "ADSK", "YUM", "CTSH", "HPQ", "GLW", "WBA", "KR", "STZ",
            "BLL", "CARR", "OTIS", "PYPL", "INTC", "CNC", "D", "EXC", "XEL", "ED",
            "WEC", "AEE", "LNT", "NI", "PEG", "PPL", "DTE", "PCG", "SRE", "ATO", 
            "CMS", "PNW", "ETR", "FE", "ES", "AES", "LYB", "DOW", "DD", "PPG", 
            "APD", "NEM", "GOLD", "AA", "X", "CLF"
        ]
        
        # Deduplicate symbols while preserving order
        self.sp500_symbols = list(dict.fromkeys(raw_symbols))
        
        logger.info(f"Configured for {len(self.sp500_symbols)} S&P 500 symbols")
    
    def acquire_data_for_date(self, target_date: date) -> Dict:
        """
        Acquire stock data from Yahoo Finance for a specific date.
        
        Args:
            target_date: The date to acquire data for
            
        Returns:
            Dict with success status and processing information
        """
        logger.info(f"Starting Yahoo Finance acquisition for {target_date}")
        
        try:
            # Step 1: Fetch market data from Yahoo Finance
            market_data = self._fetch_yahoo_data()
            
            # Step 2: Get historical price data for target date and previous trading day
            price_data_multi = self._fetch_price_data(target_date)
            
            # Step 3: Store data for all dates with complete price information
            stored_dates = self._store_multi_date_data(market_data, price_data_multi, target_date)
            
            stored_count = sum(stored_dates.values())
            
            logger.info(f"Successfully acquired and stored {stored_count} stocks for {target_date}")
            
            return {
                "success": True,
                "symbols_processed": stored_count,
                "date": target_date.isoformat(),
                "data_source": "yahoo_finance",
                "note": "Real market caps from Yahoo Finance"
            }
            
        except Exception as e:
            logger.error(f"Yahoo Finance acquisition failed for {target_date}: {str(e)}")
            self._cleanup_partial_data(target_date)
            raise e
    
    def _fetch_yahoo_data(self) -> Dict:
        """Fetch market cap and company info from Yahoo Finance with strict daily market cap calculation."""
        logger.info(f"Fetching market data for {len(self.sp500_symbols)} symbols")
        
        try:
            # Create ticker string for batch fetch
            ticker_string = " ".join(self.sp500_symbols)
            
            # Batch fetch market data
            tickers = Ticker(ticker_string)
            price_info = tickers.price  # Current price info including market cap
            key_stats = tickers.key_stats  # Get shares outstanding for precise calculation
            profile_info = tickers.asset_profile  # Company info
            
            market_data = {}
            
            for symbol in self.sp500_symbols:
                try:
                    price_data = price_info.get(symbol, {})
                    stats_data = key_stats.get(symbol, {}) if key_stats else {}
                    profile_data = profile_info.get(symbol, {})
                    
                    # Try to get shares outstanding for precise market cap calculation
                    shares_outstanding = stats_data.get('sharesOutstanding')
                    current_price = price_data.get('regularMarketPrice')
                    snapshot_market_cap = price_data.get("marketCap")
                    
                    # Compute market cap: prefer shares × price, fall back to snapshot
                    market_cap = None
                    market_cap_source = "unknown"
                    
                    if shares_outstanding and current_price and shares_outstanding > 0 and current_price > 0:
                        market_cap = shares_outstanding * current_price
                        market_cap_source = "computed_shares_price"
                        logger.debug(f"{symbol}: Computed market cap from {shares_outstanding:,} shares × ${current_price:.2f} = ${market_cap/1e9:.1f}B")
                    elif snapshot_market_cap and snapshot_market_cap > 0:
                        market_cap = snapshot_market_cap
                        market_cap_source = "snapshot"
                        logger.debug(f"{symbol}: Using snapshot market cap ${market_cap/1e9:.1f}B")
                    
                    if market_cap and market_cap > 0:
                        market_data[symbol] = {
                            "market_cap": market_cap,
                            "market_cap_source": market_cap_source,
                            "shares_outstanding": shares_outstanding,
                            "company_name": profile_data.get("longName", symbol),
                            "sector": profile_data.get("sector"),
                            "industry": profile_data.get("industry"),
                            "country": profile_data.get("country", "US")
                        }
                    else:
                        logger.warning(f"REJECTED {symbol}: No valid market cap (computed={shares_outstanding and current_price}, snapshot={snapshot_market_cap})")
                        
                except Exception as e:
                    logger.warning(f"Failed to get data for {symbol}: {e}")
                    continue
            
            # Log market cap source distribution
            computed_count = sum(1 for d in market_data.values() if d['market_cap_source'] == 'computed_shares_price')
            snapshot_count = sum(1 for d in market_data.values() if d['market_cap_source'] == 'snapshot')
            logger.info(f"Market cap sources: {computed_count} computed from shares×price, {snapshot_count} from snapshot")
            logger.info(f"Successfully fetched market data for {len(market_data)} symbols")
            return market_data
            
        except Exception as e:
            raise Exception(f"Failed to fetch Yahoo Finance data: {str(e)}")
    
    def _fetch_price_data(self, target_date: date) -> Dict:
        """Fetch historical price data for target date AND previous trading day with STRICT validation."""
        logger.info(f"Fetching price data for {target_date} and previous trading day with strict validation")
        
        try:
            # Create ticker string for batch fetch
            ticker_string = " ".join(self.sp500_symbols)
            tickers = Ticker(ticker_string)
            
            # Fetch historical data for target date AND previous days
            # Need at least 10 days of history to ensure we get target date + previous trading days
            start_date = target_date - pd.Timedelta(days=10)
            end_date = target_date + pd.Timedelta(days=1)
            
            logger.info(f"Fetching historical data from {start_date} to {end_date}")
            history = tickers.history(start=start_date.isoformat(), end=end_date.isoformat())
            
            # Structure: {date: {symbol: price_data}}
            price_data_by_date = {}
            
            if isinstance(history, pd.DataFrame) and not history.empty:
                # Get all unique dates in the data
                try:
                    if hasattr(history.index, 'get_level_values'):
                        all_dates = pd.to_datetime(history.index.get_level_values('date')).date
                        unique_dates = sorted(set(all_dates))
                    else:
                        all_dates = pd.to_datetime(history.index).date
                        unique_dates = sorted(set(all_dates))
                except Exception as idx_error:
                    logger.warning(f"Date extraction error: {idx_error}")
                    # Fallback: try to parse dates from index as strings
                    unique_dates = [target_date]  # fallback to target date only
                
                logger.info(f"Found data for dates: {unique_dates}")
                
                # Process each date
                for date_to_process in unique_dates:
                    date_data = self._extract_price_data_for_date(history, date_to_process)
                    if date_data:
                        price_data_by_date[date_to_process] = date_data
                        logger.info(f"Extracted {len(date_data)} symbols for {date_to_process}")
                
            else:
                raise Exception(f"No historical data returned from Yahoo Finance for date range")
            
            # Ensure we have data for target date
            if target_date not in price_data_by_date:
                raise Exception(f"No price data available for target date {target_date} - possibly non-trading day")
            
            # STRICT VALIDATION: Target date must have sufficient coverage
            target_data = price_data_by_date[target_date]
            min_required = 150
            if len(target_data) < min_required:
                raise Exception(f"Data quality insufficient for {target_date}: only {len(target_data)} complete stocks; need ≥{min_required} to ensure ≥100 valid constituents for equal-weight index")
            
            logger.info(f"Successfully validated multi-date price data: {len(price_data_by_date)} dates")
            return price_data_by_date
            
        except Exception as e:
            # NO FALLBACK - fail fast if price data is insufficient
            logger.error(f"Critical failure in price data acquisition: {str(e)}")
            raise Exception(f"Price data acquisition failed: {str(e)}")
    
    def _extract_price_data_for_date(self, history: pd.DataFrame, target_date: date) -> Dict:
        """Extract and validate price data for a specific date from history DataFrame."""
        price_data = {}
        missing_data_count = 0
        
        # Filter for the specific date
        try:
            if hasattr(history.index, 'get_level_values'):
                date_index = history.index.get_level_values('date')
                date_mask = pd.to_datetime(date_index).date == target_date
                target_data = history[date_mask]
            else:
                date_mask = pd.to_datetime(history.index).date == target_date
                target_data = history[date_mask]
        except Exception as idx_error:
            logger.warning(f"Date filtering error for {target_date}: {idx_error}")
            return {}
        
        if target_data.empty:
            logger.warning(f"No data available for {target_date}")
            return {}
        
        # Extract data for each symbol
        for symbol in self.sp500_symbols:
            try:
                # Handle different DataFrame structures for symbol extraction
                if hasattr(target_data.index, 'get_level_values') and 'symbol' in target_data.index.names:
                    symbol_data = target_data[target_data.index.get_level_values('symbol') == symbol]
                else:
                    if symbol in target_data.index:
                        symbol_data = target_data.loc[[symbol]]
                    elif hasattr(target_data, 'columns') and symbol in target_data.columns:
                        symbol_data = target_data[[symbol]].T
                    else:
                        missing_data_count += 1
                        continue
                
                if not symbol_data.empty:
                    row = symbol_data.iloc[0]
                    
                    # STRICT VALIDATION
                    open_price = row.get("open") or row.get("Open")
                    high_price = row.get("high") or row.get("High")
                    low_price = row.get("low") or row.get("Low")
                    close_price = row.get("close") or row.get("Close")
                    adjusted_close = row.get("adjclose") or row.get("Adj Close")
                    volume = row.get("volume") or row.get("Volume")
                    
                    # Validate all required fields
                    if not all([open_price, high_price, low_price, close_price, adjusted_close]):
                        missing_data_count += 1
                        continue
                        
                    if not all(p > 0 for p in [open_price, high_price, low_price, close_price, adjusted_close]):
                        missing_data_count += 1
                        continue
                    
                    if not volume or volume <= 0:
                        missing_data_count += 1
                        continue
                    
                    # All validations passed
                    price_data[symbol] = {
                        "open_price": float(open_price),
                        "high_price": float(high_price),
                        "low_price": float(low_price),
                        "close_price": float(close_price),
                        "adjusted_close": float(adjusted_close),
                        "volume": int(volume)
                    }
                else:
                    missing_data_count += 1
                    
            except Exception as e:
                missing_data_count += 1
                continue
        
        if price_data:
            logger.debug(f"Extracted {len(price_data)} validated symbols for {target_date}, rejected {missing_data_count}")
        
        return price_data
    
    def _store_multi_date_data(self, market_data: Dict, price_data_multi: Dict, target_date: date) -> Dict:
        """Store data for target date and any previous trading days found in the price data."""
        stored_dates = {}
        
        for data_date, price_data in price_data_multi.items():
            try:
                # Combine market caps with price data for this date
                combined_data = self._combine_market_and_price_data(market_data, price_data, data_date)
                
                if not combined_data.empty:
                    # Store the combined data
                    stored_count = self._store_stock_data(combined_data, data_date)
                    stored_dates[data_date] = stored_count
                    logger.info(f"Stored {stored_count} stocks for {data_date}")
                else:
                    logger.warning(f"No valid combined data for {data_date}")
                    stored_dates[data_date] = 0
                    
            except Exception as e:
                logger.error(f"Failed to store data for {data_date}: {e}")
                stored_dates[data_date] = 0
                continue
        
        return stored_dates
    
    def _combine_market_and_price_data(self, market_data: Dict, price_data: Dict, target_date: date) -> pd.DataFrame:
        """Combine market cap data with price data - STRICT validation, NO placeholders."""
        logger.info("Combining market and price data with strict validation")
        
        combined_records = []
        rejected_count = 0
        
        for symbol, market_info in market_data.items():
            try:
                price_info = price_data.get(symbol, {})
                
                # STRICT VALIDATION: Reject if essential data is missing
                market_cap = market_info.get("market_cap")
                close_price = price_info.get("close_price")
                adjusted_close = price_info.get("adjusted_close")
                
                # Require both market cap and price data - NO PLACEHOLDERS
                if not market_cap or market_cap <= 0:
                    logger.warning(f"REJECTED {symbol}: Missing or invalid market cap ({market_cap})")
                    rejected_count += 1
                    continue
                    
                if not close_price or close_price <= 0:
                    logger.warning(f"REJECTED {symbol}: Missing or invalid close price ({close_price})")
                    rejected_count += 1
                    continue
                    
                if not adjusted_close or adjusted_close <= 0:
                    logger.warning(f"REJECTED {symbol}: Missing or invalid adjusted close ({adjusted_close})")
                    rejected_count += 1
                    continue
                
                # All essential data present - create record
                record = {
                    "symbol": symbol,
                    "company_name": market_info.get("company_name", symbol),
                    "sector": market_info.get("sector"),
                    "industry": market_info.get("industry"),
                    "market_cap": market_cap,
                    "market_cap_source": market_info.get("market_cap_source", "unknown"),
                    "shares_outstanding": market_info.get("shares_outstanding"),
                    "country": market_info.get("country", "US"),
                    "open_price": price_info.get("open_price"),
                    "high_price": price_info.get("high_price"),
                    "low_price": price_info.get("low_price"),
                    "close_price": close_price,  # NO PLACEHOLDER - validated above
                    "adjusted_close": adjusted_close,  # NO PLACEHOLDER - validated above
                    "volume": price_info.get("volume")
                }
                
                combined_records.append(record)
                
            except Exception as e:
                logger.warning(f"REJECTED {symbol}: Data processing error - {e}")
                rejected_count += 1
                continue
        
        df = pd.DataFrame(combined_records)
        
        # NO PRE-SELECTION: Store ALL valid stocks, let index builder choose top 100
        logger.info(f"Validated data for {len(df)} stocks, rejected {rejected_count} stocks")
        logger.info("NO pre-selection applied - all valid stocks will be stored")
        
        # Minimum data quality check - ensure sufficient candidates for index selection
        min_required = 150
        if len(df) < min_required:
            raise Exception(f"Data quality insufficient for {target_date}: only {len(df)} complete stocks; need ≥{min_required} to ensure ≥100 valid constituents for equal-weight index")
        
        return df
    
    def _store_stock_data(self, df: pd.DataFrame, target_date: date) -> int:
        """Store ALL validated stocks (no pre-selection) in both tables."""
        logger.info(f"Storing {len(df)} validated stock records for {target_date} (NO pre-selection)")
        
        try:
            # Sort by market cap descending for proper ranking
            df = df.sort_values('market_cap', ascending=False).reset_index(drop=True)
            
            stocks_records = []
            daily_records = []
            
            # Calculate total market cap for S&P 500 weight calculation
            total_market_cap = df['market_cap'].sum()
            
            for i, (_, row) in enumerate(df.iterrows()):
                symbol = row['symbol']
                market_cap = int(row['market_cap'])
                company_name = row['company_name']
                
                # Calculate S&P 500 weight (approximate, based on relative market cap)
                sp500_weight = row['market_cap'] / total_market_cap
                
                # Record for stocks table - ALL validated stocks, not just top 100
                stocks_record = {
                    'symbol': symbol,
                    'date': target_date,  # Use date object, not ISO string
                    'company_name': company_name,
                    'sector': row['sector'],
                    'industry': row['industry'],
                    'market_cap': market_cap,
                    'shares_outstanding': row.get('shares_outstanding'),  # From market data if available
                    'sp500_weight': float(sp500_weight),
                    'sp500_rank': i + 1,  # Rank by market cap - NO limit at 100
                    'country': row['country'],
                    'created_at': datetime.now()
                }
                stocks_records.append(stocks_record)
                
                # Record for daily_stock_data table - NO PLACEHOLDERS
                daily_record = {
                    'symbol': symbol,
                    'date': target_date,  # Use date object, not ISO string
                    'open_price': row['open_price'],  # Already validated - no .get()
                    'high_price': row['high_price'],  # Already validated
                    'low_price': row['low_price'],  # Already validated
                    'close_price': row['close_price'],  # Already validated - NO placeholder
                    'adjusted_close': row['adjusted_close'],  # Already validated
                    'volume': row['volume'],  # Already validated
                    'shares_outstanding': None,
                    'market_cap': market_cap,
                    'created_at': datetime.now()
                }
                daily_records.append(daily_record)
            
            # Store both datasets
            stocks_df = pd.DataFrame(stocks_records)
            daily_df = pd.DataFrame(daily_records)
            
            # Use proper conflict handling to avoid duplicates
            stocks_count = self.db.bulk_insert_df(
                'stocks', stocks_df, if_exists='append',
                on_conflict='do_nothing', conflict_target=['symbol', 'date']
            )
            daily_count = self.db.bulk_insert_df(
                'daily_stock_data', daily_df, if_exists='append', 
                on_conflict='do_nothing', conflict_target=['symbol', 'date']
            )
            
            logger.info(f"Successfully stored {stocks_count} stocks and {daily_count} daily records")
            logger.info(f"Top 5 stocks by market cap: {[row['symbol'] for row in stocks_records[:5]]}")
            logger.info(f"Market cap range: ${stocks_records[0]['market_cap']/1e9:.1f}B to ${stocks_records[-1]['market_cap']/1e9:.1f}B")
            
            return stocks_count
            
        except Exception as e:
            logger.error(f"Failed to store stock data: {str(e)}")
            raise e
    
    def _cleanup_partial_data(self, target_date: date):
        """Clean up any partially inserted data."""
        try:
            stocks_delete = "DELETE FROM stocks WHERE date = ?"
            daily_delete = "DELETE FROM daily_stock_data WHERE date = ?"
            
            self.db.execute_query(stocks_delete, [target_date.isoformat()])
            self.db.execute_query(daily_delete, [target_date.isoformat()])
            
            logger.info(f"Cleaned up partial data for {target_date}")
        except Exception as e:
            logger.warning(f"Could not clean up partial data: {str(e)}")


def main():
    """CLI entry point with support for single date or date range ingestion."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Yahoo Finance data acquisition")
    parser.add_argument("--date", type=str, help="Target date (YYYY-MM-DD), defaults to today")
    parser.add_argument("--start", type=str, help="Start date for range ingestion (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, help="End date for range ingestion (YYYY-MM-DD)")
    parser.add_argument("--days", type=int, help="Number of trading days to ingest (works with --start or --date)", default=1)
    
    args = parser.parse_args()
    
    try:
        service = YahooFinanceAcquisitionService()
        
        # Determine date range
        if args.start and args.end:
            # Range mode: --start YYYY-MM-DD --end YYYY-MM-DD
            start_date = datetime.strptime(args.start, "%Y-%m-%d").date()
            end_date = datetime.strptime(args.end, "%Y-%m-%d").date()
            dates_to_process = _generate_date_range(start_date, end_date)
            
        elif args.start and args.days:
            # Days mode: --start YYYY-MM-DD --days N
            start_date = datetime.strptime(args.start, "%Y-%m-%d").date()
            dates_to_process = _generate_trading_days(start_date, args.days)
            
        elif args.date and args.days > 1:
            # Days mode: --date YYYY-MM-DD --days N
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
            dates_to_process = _generate_trading_days(target_date, args.days)
            
        elif args.date:
            # Single date mode: --date YYYY-MM-DD
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
            dates_to_process = [target_date]
            
        else:
            # Default: today only
            dates_to_process = [date.today()]
        
        print(f"📅 Processing {len(dates_to_process)} dates: {dates_to_process[0]} to {dates_to_process[-1]}")
        
        # Process each date
        total_symbols = 0
        successful_dates = 0
        
        for target_date in dates_to_process:
            try:
                logger.info(f"Processing date: {target_date}")
                result = service.acquire_data_for_date(target_date)
                
                if result['success']:
                    successful_dates += 1
                    total_symbols += result['symbols_processed']
                    print(f"  ✅ {target_date}: {result['symbols_processed']} symbols")
                else:
                    print(f"  ❌ {target_date}: Failed")
                    
            except Exception as date_error:
                logger.error(f"Failed to process {target_date}: {str(date_error)}")
                print(f"  ❌ {target_date}: {str(date_error)}")
                continue
        
        print(f"\n🎯 SUMMARY:")
        print(f"   Successful dates: {successful_dates}/{len(dates_to_process)}")
        print(f"   Total symbols processed: {total_symbols}")
        print(f"   Data source: yahoo_finance")
        print(f"   Note: Real market caps with multi-date support")
        
        if successful_dates == 0:
            raise Exception("No dates processed successfully")
        
    except Exception as e:
        logger.error(f"Data acquisition failed: {str(e)}")
        print(f"❌ ERROR: {e}")
        sys.exit(1)

def _generate_date_range(start_date: date, end_date: date) -> List[date]:
    """Generate list of dates between start and end (inclusive)."""
    dates = []
    current = start_date
    while current <= end_date:
        dates.append(current)
        current += pd.Timedelta(days=1)
    return dates

def _generate_trading_days(start_date: date, num_days: int) -> List[date]:
    """Generate approximately num_days of potential trading days."""
    dates = []
    current = start_date
    
    for _ in range(num_days * 2):  # Generate more days to account for weekends
        # Skip weekends (basic approximation)
        if current.weekday() < 5:  # Monday = 0, Friday = 4
            dates.append(current)
            if len(dates) >= num_days:
                break
        current += pd.Timedelta(days=1)
    
    return dates[:num_days]


if __name__ == "__main__":
    main()
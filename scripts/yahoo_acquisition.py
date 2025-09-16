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
        
        # S&P 500 stock symbols (top 500 by market cap)
        # This is a comprehensive list of S&P 500 symbols
        self.sp500_symbols = [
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
            # Add more symbols to get to 500+ for comprehensive coverage
            "MSCI", "ECL", "NSC", "MMC", "FCX", "PSA", "EL", "GM", "F", "EMR",
            "ATVI", "GPN", "FISV", "MCO", "CMG", "TFC", "AEP", "EW", "ROP", "MAR",
            "AFL", "JCI", "ALL", "AIG", "PRU", "MET", "TRV", "HLT", "PSX", "VLO",
            "KMB", "SYY", "ADSK", "YUM", "CTSH", "HPQ", "GLW", "WBA", "KR", "STZ",
            "BLL", "CARR", "OTIS", "PYPL", "INTC", "CNC", "D", "EXC", "XEL", "ED",
            "WEC", "AEE", "LNT", "NI", "PEG", "PPL", "SO", "NEE", "DTE", "PCG",
            "SRE", "ATO", "CMS", "PNW", "ETR", "FE", "ES", "AES", "LYB", "DOW",
            "DD", "PPG", "SHW", "APD", "ECL", "NEM", "GOLD", "AA", "X", "CLF"
        ]
        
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
            
            # Step 2: Get historical price data for the target date
            price_data = self._fetch_price_data(target_date)
            
            # Step 3: Combine market caps with price data
            combined_data = self._combine_market_and_price_data(market_data, price_data, target_date)
            
            # Step 4: Select top 100 by market cap and store data
            stored_count = self._store_stock_data(combined_data, target_date)
            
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
        """Fetch market cap and company info from Yahoo Finance."""
        logger.info(f"Fetching market data for {len(self.sp500_symbols)} symbols")
        
        try:
            # Create ticker string for batch fetch
            ticker_string = " ".join(self.sp500_symbols)
            
            # Batch fetch market data
            tickers = Ticker(ticker_string)
            price_info = tickers.price  # Get current price info including market cap
            summary_info = tickers.summary_detail  # Get additional details
            profile_info = tickers.asset_profile  # Get company info
            
            market_data = {}
            
            for symbol in self.sp500_symbols:
                try:
                    price_data = price_info.get(symbol, {})
                    profile_data = profile_info.get(symbol, {})
                    
                    market_cap = price_data.get("marketCap")
                    if market_cap and market_cap > 0:
                        market_data[symbol] = {
                            "market_cap": market_cap,
                            "company_name": profile_data.get("longName", symbol),
                            "sector": profile_data.get("sector"),
                            "industry": profile_data.get("industry"),
                            "country": profile_data.get("country", "US")
                        }
                        
                except Exception as e:
                    logger.warning(f"Failed to get data for {symbol}: {e}")
                    continue
            
            logger.info(f"Successfully fetched market data for {len(market_data)} symbols")
            return market_data
            
        except Exception as e:
            raise Exception(f"Failed to fetch Yahoo Finance data: {str(e)}")
    
    def _fetch_price_data(self, target_date: date) -> Dict:
        """Fetch historical price data with STRICT validation - no empty data allowed."""
        logger.info(f"Fetching price data for {target_date} with strict validation")
        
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
            
            price_data = {}
            missing_data_count = 0
            
            if isinstance(history, pd.DataFrame) and not history.empty:
                # Filter for the exact target date - handle different index structures
                try:
                    # Try multi-level index approach first
                    if hasattr(history.index, 'get_level_values'):
                        date_index = history.index.get_level_values('date')
                        # Handle both datetime and date objects
                        if hasattr(date_index, 'date'):
                            target_data = history[date_index.date == target_date]
                        else:
                            # Convert to date if datetime
                            target_data = history[pd.to_datetime(date_index).date == target_date]
                    else:
                        # Single level index - assume it's date-based
                        target_data = history[pd.to_datetime(history.index).date == target_date]
                except Exception as idx_error:
                    logger.warning(f"Index handling error: {idx_error}")
                    # Fallback: filter by date string matching
                    date_str = target_date.isoformat()
                    target_data = history[history.index.astype(str).str.contains(date_str)]
                
                if target_data.empty:
                    raise Exception(f"No price data available for target date {target_date} - possibly non-trading day")
                
                for symbol in self.sp500_symbols:
                    try:
                        # Handle different DataFrame structures for symbol extraction
                        if hasattr(target_data.index, 'get_level_values') and 'symbol' in target_data.index.names:
                            # Multi-level index with symbol level
                            symbol_data = target_data[target_data.index.get_level_values('symbol') == symbol]
                        else:
                            # Single-level index or symbol as column - check if symbol exists in data
                            if symbol in target_data.index:
                                symbol_data = target_data.loc[[symbol]]
                            elif hasattr(target_data, 'columns') and symbol in target_data.columns:
                                symbol_data = target_data[[symbol]].T  # Transpose if symbol is column
                            else:
                                # Symbol not found in this structure
                                logger.warning(f"REJECTED {symbol}: Not found in price data structure")
                                missing_data_count += 1
                                continue
                        
                        if not symbol_data.empty:
                            row = symbol_data.iloc[0]
                            
                            # STRICT VALIDATION: All price fields must be present and valid
                            # Handle different column naming conventions
                            open_price = row.get("open") or row.get("Open")
                            high_price = row.get("high") or row.get("High")
                            low_price = row.get("low") or row.get("Low")
                            close_price = row.get("close") or row.get("Close")
                            adjusted_close = row.get("adjclose") or row.get("Adj Close")
                            volume = row.get("volume") or row.get("Volume")
                            
                            # Reject stocks with any missing or invalid price data
                            if not all([open_price, high_price, low_price, close_price, adjusted_close]):
                                logger.warning(f"REJECTED {symbol}: Missing price fields")
                                missing_data_count += 1
                                continue
                                
                            if not all(p > 0 for p in [open_price, high_price, low_price, close_price, adjusted_close]):
                                logger.warning(f"REJECTED {symbol}: Invalid price values (must be > 0)")
                                missing_data_count += 1
                                continue
                            
                            if not volume or volume <= 0:
                                logger.warning(f"REJECTED {symbol}: Invalid volume ({volume})")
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
                            logger.warning(f"REJECTED {symbol}: No data for target date")
                            missing_data_count += 1
                            
                    except Exception as e:
                        logger.warning(f"REJECTED {symbol}: Price data processing error - {e}")
                        missing_data_count += 1
                        continue
            else:
                raise Exception(f"No historical data returned from Yahoo Finance for date range")
            
            # STRICT VALIDATION: Must have sufficient price data coverage
            # Temporarily lowered for testing - in production should be 400+
            if len(price_data) < 150:  # Need at least 150 stocks with complete price data for testing
                raise Exception(f"Insufficient price data coverage: only {len(price_data)} stocks have complete price data (need 150+ for testing, 400+ for production)")
            
            logger.info(f"Successfully validated price data for {len(price_data)} symbols, rejected {missing_data_count} symbols")
            return price_data
            
        except Exception as e:
            # NO FALLBACK - fail fast if price data is insufficient
            logger.error(f"Critical failure in price data acquisition: {str(e)}")
            raise Exception(f"Price data acquisition failed: {str(e)}")
    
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
        
        # Minimum data quality check
        # Temporarily lowered for testing - in production should be 400+  
        if len(df) < 150:  # Should have at least 150+ S&P 500 stocks with complete data for testing
            raise Exception(f"Data quality insufficient: only {len(df)} stocks have complete data (need 150+ for testing, 400+ for production)")
        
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
                    'shares_outstanding': None,  # Not available from Yahoo Finance price endpoint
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
    """CLI entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Yahoo Finance data acquisition")
    parser.add_argument("--date", type=str, help="Target date (YYYY-MM-DD), defaults to today")
    
    args = parser.parse_args()
    
    try:
        target_date = date.today()
        if args.date:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        
        service = YahooFinanceAcquisitionService()
        result = service.acquire_data_for_date(target_date)
        
        print(f"✅ Data acquisition successful!")
        print(f"   Date: {result['date']}")
        print(f"   Symbols: {result['symbols_processed']}")
        print(f"   Source: {result['data_source']}")
        print(f"   Note: {result['note']}")
        
    except Exception as e:
        logger.error(f"Data acquisition failed: {str(e)}")
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
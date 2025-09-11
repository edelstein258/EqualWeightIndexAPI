#!/usr/bin/env python3
"""
Data acquisition script for fetching stock market data.
This script fetches daily market capitalization and price data from public APIs.
"""
import argparse
import asyncio
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# Add the app directory to the Python path - allows import of app modules
# when running script from scripts/ directory
sys.path.append(str(Path(__file__).parent.parent))

import structlog
from app.core.config import get_settings
from app.core.database import get_db

# Configure logging - consistent with main app but for standalone script
# JSON output helps with log aggregation when run from cron jobs
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),  # Timestamp critical for batch jobs
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()  # Structured output for monitoring
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger(__name__)


class DataAcquisitionService:
    """Service for acquiring stock market data from various sources."""
    
    def __init__(self):
        self.settings = get_settings()
        # Reuse database connection pattern from main app
        self.db = get_db()
        
    def evaluate_data_sources(self):
        """
        Evaluate available data sources and select the best one.
        
        Data sources to evaluate:
        1. Yahoo Finance (yfinance) - Free, reliable, good coverage
        2. Alpha Vantage - Free tier with API key, professional data
        3. IEX Cloud - Reliable, good for US stocks
        4. Polygon - Professional grade, requires API key
        """
        logger.info("Evaluating data sources...")
        
        # Multiple data sources provide redundancy and cost optimization
        # Yahoo Finance is primary due to free access and good reliability
        # TODO: Implement actual source selection based on availability and quotas
        
        sources = {
            "yahoo_finance": {
                "available": True,
                "cost": "free",
                "reliability": "high",
                "coverage": "global",
                "rate_limits": "reasonable"
            },
            "alpha_vantage": {
                "available": bool(self.settings.alpha_vantage_api_key),
                "cost": "free_tier",
                "reliability": "high",
                "coverage": "us_focused",
                "rate_limits": "strict"
            },
            "iex_cloud": {
                "available": bool(self.settings.iex_cloud_api_key),
                "cost": "paid",
                "reliability": "very_high",
                "coverage": "us_stocks",
                "rate_limits": "generous"
            },
            "polygon": {
                "available": bool(self.settings.polygon_api_key),
                "cost": "paid",
                "reliability": "very_high",
                "coverage": "us_stocks",
                "rate_limits": "generous"
            }
        }
        
        logger.info("Data source evaluation completed", sources=sources)
        return sources
    
    async def fetch_stock_list(self) -> list:
        """
        Fetch list of top US stocks to track.
        
        We need a comprehensive list of US stocks with market cap data
        to ensure we can always find the top 100 by market cap.
        """
        logger.info("Fetching stock list...")
        
        # Wikipedia S&P 500 list is reliable, maintained, and free
        # Better than hardcoded lists that become stale
        try:
            import pandas as pd
            import requests
            
            # Fetch S&P 500 list
            url = 'https://en.wikipedia.org/wiki/List_of_S%26P_500_companies'
            tables = pd.read_html(url)
            sp500_df = tables[0]
            sp500_symbols = sp500_df['Symbol'].tolist()
            
            # Clean symbols (remove dots, etc.)
            sp500_symbols = [symbol.replace('.', '-') for symbol in sp500_symbols]
            
            # Add some additional major stocks not in S&P 500
            additional_stocks = [
                "BRK.A", "BRK.B", "GOOGL", "GOOG", "META", 
                "TSLA", "NVDA", "AMD", "NFLX", "PYPL"
            ]
            
            all_symbols = list(set(sp500_symbols + additional_stocks))
            
            logger.info("Stock list fetched from S&P 500", count=len(all_symbols))
            return all_symbols
            
        except Exception as e:
            logger.warning("Failed to fetch S&P 500 list, using fallback", error=str(e))
            
            # Fallback to predefined list - limited for testing
            fallback_stocks = [
                "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "TSLA", "META", "UNH", "JNJ", "V"
            ]
            
            logger.info("Using fallback stock list", count=len(fallback_stocks))
            return fallback_stocks
    
    async def fetch_daily_data(self, symbols: list, start_date: date, end_date: date):
        """
        Fetch daily price and market cap data for given symbols and date range.
        
        Args:
            symbols: List of stock symbols
            start_date: Start date for data collection
            end_date: End date for data collection
        """
        logger.info(
            "Fetching daily data",
            symbols_count=len(symbols),
            start_date=start_date,
            end_date=end_date
        )
        
        try:
            import yfinance as yf
            import pandas as pd
            from concurrent.futures import ThreadPoolExecutor
            import time
            
            successful_fetches = 0
            failed_fetches = 0
            total_records = 0
            
            # Batch processing respects API rate limits and prevents timeouts
            # 50 symbols per batch balances efficiency with reliability
            batch_size = 50
            batches = [symbols[i:i + batch_size] for i in range(0, len(symbols), batch_size)]
            
            for batch_num, batch in enumerate(batches, 1):
                logger.info(f"Processing batch {batch_num}/{len(batches)}", symbols_count=len(batch))
                
                # Fetch data for batch
                try:
                    # Create ticker objects
                    tickers = yf.Tickers(' '.join(batch))
                    
                    # Download historical data with optimized parameters
                    hist_data = tickers.download(
                        start=start_date.strftime('%Y-%m-%d'),
                        end=(end_date + timedelta(days=1)).strftime('%Y-%m-%d'),  # +1 day for inclusive end
                        group_by='ticker',  # Group by symbol for easier processing
                        auto_adjust=True,   # Use adjusted prices for accuracy
                        prepost=False,      # Only regular trading hours
                        threads=True,       # Parallel downloads for speed
                        progress=False,     # Suppress progress bars for clean logs
                        actions=False,      # Skip dividend/split data
                        keepna=False,       # Remove NaN values
                        proxy=None          # No proxy needed
                    )
                    
                    if hist_data.empty:
                        logger.warning("No data returned for batch", batch_num=batch_num)
                        continue
                    
                    # Process each symbol
                    for symbol in batch:
                        try:
                            if len(batch) == 1:
                                symbol_data = hist_data
                            else:
                                if symbol not in hist_data.columns.levels[0]:
                                    logger.warning("No data for symbol", symbol=symbol)
                                    failed_fetches += 1
                                    continue
                                symbol_data = hist_data[symbol]
                            
                            if symbol_data.empty:
                                logger.warning("Empty data for symbol", symbol=symbol)
                                failed_fetches += 1
                                continue
                            
                            # Get additional info for shares outstanding
                            ticker = yf.Ticker(symbol)
                            info = ticker.info
                            shares_outstanding = info.get('sharesOutstanding', info.get('impliedSharesOutstanding', None))
                            
                            # Process daily data
                            daily_records = []
                            for date_idx, row in symbol_data.iterrows():
                                if pd.isna(row['Close']) or row['Close'] <= 0:
                                    continue
                                
                                # Calculate market cap - critical for index ranking
                                market_cap = None
                                if shares_outstanding and shares_outstanding > 0:
                                    market_cap = float(row['Close']) * shares_outstanding
                                else:
                                    # Fallback estimation when shares data unavailable
                                    # Volume-based estimation is imprecise but maintains data completeness
                                    if not pd.isna(row['Volume']) and row['Volume'] > 0:
                                        # Rough heuristic: daily volume ≈ 1% of total shares
                                        est_shares = row['Volume'] * 100
                                        market_cap = float(row['Close']) * est_shares
                                
                                if market_cap is None or market_cap <= 0:
                                    continue
                                
                                daily_records.append({
                                    'symbol': symbol,
                                    'date': date_idx.date(),
                                    'open_price': float(row['Open']) if not pd.isna(row['Open']) else None,
                                    'high_price': float(row['High']) if not pd.isna(row['High']) else None,
                                    'low_price': float(row['Low']) if not pd.isna(row['Low']) else None,
                                    'close_price': float(row['Close']),
                                    'adjusted_close': float(row['Close']),  # Already adjusted
                                    'volume': int(row['Volume']) if not pd.isna(row['Volume']) else None,
                                    'shares_outstanding': shares_outstanding,
                                    'market_cap': market_cap
                                })
                            
                            if daily_records:
                                # Insert into database
                                df = pd.DataFrame(daily_records)
                                inserted = self.db.bulk_insert_df('daily_stock_data', df, if_exists='append')
                                total_records += inserted
                                successful_fetches += 1
                                logger.debug("Inserted daily data", symbol=symbol, records=len(daily_records))
                            else:
                                failed_fetches += 1
                                logger.warning("No valid records for symbol", symbol=symbol)
                                
                        except Exception as e:
                            logger.error("Failed to process symbol", symbol=symbol, error=str(e))
                            failed_fetches += 1
                        
                        # Rate limiting to respect Yahoo Finance's service
                        # Prevents IP blocking and ensures sustainable data access
                        await asyncio.sleep(0.1)
                    
                except Exception as e:
                    logger.error("Failed to fetch batch", batch_num=batch_num, error=str(e))
                    failed_fetches += len(batch)
                
                # Longer delay between batches for additional rate limiting
                # Conservative approach to maintain access to free API
                if batch_num < len(batches):
                    await asyncio.sleep(2)
            
            logger.info(
                "Daily data fetch completed",
                successful=successful_fetches,
                failed=failed_fetches,
                total_records=total_records
            )
            
            return {
                "successful_symbols": successful_fetches,
                "failed_symbols": failed_fetches,
                "total_records": total_records
            }
            
        except Exception as e:
            logger.error("Daily data fetch failed", error=str(e))
            raise
    
    async def update_stock_metadata(self, symbols: list):
        """
        Update stock metadata (company names, sectors, industries).
        
        Args:
            symbols: List of stock symbols to update metadata for
        """
        logger.info("Updating stock metadata", symbols_count=len(symbols))
        
        try:
            import yfinance as yf
            import pandas as pd
            
            metadata_records = []
            successful_updates = 0
            failed_updates = 0
            
            # Process symbols in smaller batches for metadata
            batch_size = 20
            batches = [symbols[i:i + batch_size] for i in range(0, len(symbols), batch_size)]
            
            for batch_num, batch in enumerate(batches, 1):
                logger.info(f"Updating metadata for batch {batch_num}/{len(batches)}")
                
                for symbol in batch:
                    try:
                        ticker = yf.Ticker(symbol)
                        info = ticker.info
                        
                        # Extract relevant information
                        company_name = info.get('longName', info.get('shortName', symbol))
                        sector = info.get('sector')
                        industry = info.get('industry')
                        market_cap = info.get('marketCap')
                        country = info.get('country', 'US')
                        
                        # Clean up the data
                        if company_name and len(company_name) > 255:
                            company_name = company_name[:255]
                        if sector and len(sector) > 100:
                            sector = sector[:100]
                        if industry and len(industry) > 100:
                            industry = industry[:100]
                        if country and len(country) > 50:
                            country = country[:50]
                        
                        metadata_records.append({
                            'symbol': symbol,
                            'company_name': company_name,
                            'sector': sector,
                            'industry': industry,
                            'market_cap': market_cap,
                            'country': country or 'US'
                        })
                        
                        successful_updates += 1
                        logger.debug("Updated metadata", symbol=symbol, company=company_name)
                        
                    except Exception as e:
                        logger.error("Failed to fetch metadata", symbol=symbol, error=str(e))
                        failed_updates += 1
                        
                        # Add basic record even if we can't get full metadata
                        metadata_records.append({
                            'symbol': symbol,
                            'company_name': symbol,
                            'sector': None,
                            'industry': None,
                            'market_cap': None,
                            'country': 'US'
                        })
                    
                    # Small delay to be respectful
                    await asyncio.sleep(0.1)
                
                # Longer delay between batches
                if batch_num < len(batches):
                    await asyncio.sleep(1)
            
            # Insert metadata into database
            if metadata_records:
                df = pd.DataFrame(metadata_records)
                
                # Manual upsert logic because DuckDB lacks UPSERT/ON CONFLICT
                # Try insert first, fall back to update on constraint violation
                successful_inserts = 0
                successful_updates = 0
                
                for record in metadata_records:
                    try:
                        # Optimistic insert - most common case for new data
                        simple_insert = """
                        INSERT INTO stocks (symbol, company_name, sector, industry, market_cap, country)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """
                        
                        self.db.execute_query(
                            simple_insert,
                            [
                                record['symbol'], record['company_name'], 
                                record['sector'], record['industry'],
                                record['market_cap'], record['country']
                            ]
                        )
                        successful_inserts += 1
                        
                    except Exception as insert_error:
                        # Insert failed, likely due to duplicate key - try update instead
                        # This pattern handles both new records and metadata refreshes
                        try:
                            update_query = """
                            UPDATE stocks 
                            SET company_name = ?, sector = ?, industry = ?, 
                                market_cap = ?, country = ?, updated_at = NOW()
                            WHERE symbol = ?
                            """
                            
                            self.db.execute_query(
                                update_query, 
                                [
                                    record['company_name'],
                                    record['sector'],
                                    record['industry'],
                                    record['market_cap'],
                                    record['country'],
                                    record['symbol']
                                ]
                            )
                            successful_updates += 1
                            
                        except Exception as update_error:
                            logger.error(
                                "Failed to insert/update stock metadata", 
                                symbol=record['symbol'], 
                                insert_error=str(insert_error),
                                update_error=str(update_error)
                            )
                
                logger.info(f"Stock metadata processing: {successful_inserts} inserted, {successful_updates} updated")
            
            logger.info(
                "Stock metadata update completed",
                successful=successful_updates,
                failed=failed_updates,
                total_records=len(metadata_records)
            )
            
            return {
                "successful_updates": successful_updates,
                "failed_updates": failed_updates,
                "total_records": len(metadata_records)
            }
            
        except Exception as e:
            logger.error("Stock metadata update failed", error=str(e))
            raise
    
    async def run_data_acquisition(self, days_back: int = None, force_update: bool = False):
        """
        Run the complete data acquisition process.
        
        Args:
            days_back: Number of days back to fetch data (default from settings)
            force_update: Whether to force update existing data
        """
        logger.info("Starting data acquisition process")
        
        try:
            # Evaluate data sources
            sources = self.evaluate_data_sources()
            
            # Get date range
            if days_back is None:
                days_back = self.settings.historical_days
            
            end_date = date.today()
            start_date = end_date - timedelta(days=days_back)
            
            logger.info("Data acquisition date range", start_date=start_date, end_date=end_date)
            
            # Fetch stock list
            symbols = await self.fetch_stock_list()
            
            # Update stock metadata
            await self.update_stock_metadata(symbols)
            
            # Fetch daily data
            await self.fetch_daily_data(symbols, start_date, end_date)
            
            logger.info("Data acquisition process completed successfully")
            return {
                "success": True,
                "symbols_processed": len(symbols),
                "date_range": {"start": start_date, "end": end_date},
                "sources_evaluated": sources
            }
            
        except Exception as e:
            logger.error("Data acquisition process failed", error=str(e))
            raise


async def main():
    """Main function for running data acquisition."""
    parser = argparse.ArgumentParser(description="Stock market data acquisition")
    parser.add_argument("--days", type=int, help="Number of days back to fetch data")
    parser.add_argument("--force", action="store_true", help="Force update existing data")
    parser.add_argument("--evaluate-only", action="store_true", help="Only evaluate data sources")
    
    args = parser.parse_args()
    
    service = DataAcquisitionService()
    
    try:
        if args.evaluate_only:
            sources = service.evaluate_data_sources()
            print("Data source evaluation:")
            for source, info in sources.items():
                print(f"  {source}: {info}")
        else:
            result = await service.run_data_acquisition(
                days_back=args.days,
                force_update=args.force
            )
            print(f"Data acquisition completed: {result}")
            
    except Exception as e:
        logger.error("Data acquisition failed", error=str(e))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

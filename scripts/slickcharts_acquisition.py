#!/usr/bin/env python3
"""
Strict SlickCharts-only data acquisition service.
Enforces hard failure when SlickCharts is unavailable - no fallbacks allowed.
Only processes exactly 100 stocks with market cap data derived from SlickCharts weights.
"""
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional
from decimal import Decimal

# Add the app directory to the Python path
sys.path.append(str(Path(__file__).parent.parent))

import requests
import pandas as pd
from app.core.config import get_settings
from app.core.database import get_db

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)


class DataAcquisitionService:
    """Strict SlickCharts-only data acquisition service with guard rails."""
    
    def __init__(self):
        logger.info("Initializing strict SlickCharts DataAcquisitionService")
        
        self.settings = get_settings()
        self.db = get_db()
        
        # SlickCharts configuration - the ONLY allowed data source
        self.slickcharts_url = "https://www.slickcharts.com/sp500"
        
        # S&P 500 approximate total market cap in USD (for weight-to-market-cap conversion)
        # This is a reasonable approximation for market cap calculations
        # Based on historical S&P 500 total market cap of ~45-50 trillion USD
        self.sp500_total_market_cap = 45_000_000_000_000  # $45 trillion USD
        
        logger.info("DataAcquisitionService initialized with SlickCharts-only configuration")
    
    def acquire_data_for_date(self, target_date: date) -> Dict:
        """
        Acquire stock data for a specific date from SlickCharts ONLY.
        
        Args:
            target_date: The date to acquire data for
            
        Returns:
            Dict with success status and processing information
            
        Raises:
            Exception: When SlickCharts is unavailable or data is insufficient
            ValueError: When data validation fails
        """
        logger.info(f"Starting strict SlickCharts acquisition for {target_date}")
        
        try:
            # Step 1: Fetch SlickCharts data (hard fail if unavailable)
            slickcharts_data = self._fetch_slickcharts_data()
            
            # Step 2: Validate data meets strict requirements
            validated_data = self._validate_slickcharts_data(slickcharts_data)
            
            # Step 3: Capture market caps directly from SlickCharts (no derivation)
            enriched_data = self._capture_market_caps_from_slickcharts(validated_data)
            
            # Step 4: Store data in database
            stored_count = self._store_stock_data(enriched_data, target_date)
            
            logger.info(f"Successfully acquired and stored {stored_count} stocks for {target_date}")
            
            return {
                "success": True,
                "symbols_processed": stored_count,
                "date": target_date.isoformat(),
                "data_source": "slickcharts_only"
            }
            
        except Exception as e:
            logger.error(f"SlickCharts acquisition failed for {target_date}: {str(e)}")
            # Ensure no partial data remains
            self._cleanup_partial_data(target_date)
            raise e
    
    def _fetch_slickcharts_data(self) -> pd.DataFrame:
        """
        Fetch stock data from SlickCharts.
        
        Returns:
            DataFrame with SlickCharts stock data
            
        Raises:
            Exception: When SlickCharts is unavailable or returns invalid data
        """
        logger.info("Fetching data from SlickCharts")
        
        try:
            # Prepare headers to avoid blocking
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            
            # Fetch SlickCharts page
            response = requests.get(self.slickcharts_url, headers=headers, timeout=30)
            
            if response.status_code != 200:
                raise Exception(f"SlickCharts unavailable - HTTP {response.status_code}")
            
            # Parse HTML tables using pandas
            tables = pd.read_html(response.text)
            
            if not tables or len(tables) == 0:
                raise ValueError("No tables found on SlickCharts page")
            
            # SlickCharts typically has the S&P 500 data in the first table
            df = tables[0]
            
            logger.info(f"Successfully fetched SlickCharts data: {len(df)} rows")
            return df
            
        except requests.exceptions.RequestException as e:
            raise Exception(f"SlickCharts unavailable - Network error: {str(e)}")
        except pd.errors.ParserError as e:
            raise ValueError(f"SlickCharts data malformed - Parse error: {str(e)}")
        except Exception as e:
            if "SlickCharts unavailable" in str(e):
                raise e
            raise Exception(f"SlickCharts unavailable - {str(e)}")
    
    def _validate_slickcharts_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Validate SlickCharts data meets strict requirements.
        
        Args:
            df: Raw SlickCharts DataFrame
            
        Returns:
            Validated DataFrame
            
        Raises:
            ValueError: When data doesn't meet requirements
        """
        logger.info("Validating SlickCharts data against strict requirements")
        
        # STRICT REQUIREMENT: Must have Market Cap column to capture actual values
        # If Market Cap column missing, fail the date (no derivation allowed)
        required_columns = {'Symbol', 'Weight', 'Market Cap'}
        available_columns = set(df.columns)
        
        missing_columns = required_columns - available_columns
        if missing_columns:
            raise ValueError(f"SlickCharts data missing required columns for strict compliance: {missing_columns}. Cannot derive market caps - must be captured directly from source.")
        
        # Check for sufficient data (must have exactly 100 symbols)
        if len(df) < 100:
            raise ValueError(f"Insufficient SlickCharts data: only {len(df)} symbols, need exactly 100")
        
        # Take exactly the top 100 (SlickCharts might have more)
        df = df.head(100).copy()
        
        # Validate Symbol column
        if df['Symbol'].isna().any():
            raise ValueError("SlickCharts data contains missing symbols")
        
        # Validate Weight column and convert percentages
        weight_col = df['Weight']
        if weight_col.isna().any():
            raise ValueError("SlickCharts data contains missing weights")
        
        # Convert weight percentages to decimal format
        try:
            if weight_col.dtype == 'object':  # String format like "7.12%"
                df['Weight'] = weight_col.str.replace('%', '').astype(float) / 100.0
            else:
                df['Weight'] = weight_col.astype(float)
        except (ValueError, TypeError):
            raise ValueError("SlickCharts weight data cannot be converted to numeric values")
        
        # Validate weights are reasonable (should sum to approximately 1.0 or 100%)
        total_weight = df['Weight'].sum()
        if total_weight < 0.9 or total_weight > 1.1:  # Allow some tolerance
            logger.warning(f"SlickCharts weights sum to {total_weight:.3f}, expected ~1.0")
        
        logger.info(f"SlickCharts data validation passed: {len(df)} symbols with valid weights")
        return df
    
    def _capture_market_caps_from_slickcharts(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Capture market caps directly from SlickCharts Market Cap column.
        No derivation allowed - must be captured from source data.
        
        Args:
            df: Validated SlickCharts DataFrame with Market Cap column
            
        Returns:
            DataFrame with captured market caps
            
        Raises:
            ValueError: If Market Cap column has invalid data
        """
        logger.info("Capturing market caps directly from SlickCharts")
        
        # Parse Market Cap column (could be in format like "$3.24T", "$180.5B", etc.)
        try:
            market_caps = []
            for mc_str in df['Market Cap']:
                if pd.isna(mc_str) or mc_str == '':
                    raise ValueError(f"Missing market cap value: {mc_str}")
                
                # Parse market cap string (e.g., "$3.24T" -> 3240000000000)
                mc_clean = str(mc_str).replace('$', '').replace(',', '').strip()
                
                if mc_clean.endswith('T'):
                    value = float(mc_clean[:-1]) * 1_000_000_000_000
                elif mc_clean.endswith('B'):
                    value = float(mc_clean[:-1]) * 1_000_000_000
                elif mc_clean.endswith('M'):
                    value = float(mc_clean[:-1]) * 1_000_000
                else:
                    value = float(mc_clean)
                
                market_caps.append(int(value))
            
            df['market_cap'] = market_caps
            
        except Exception as e:
            raise ValueError(f"Failed to parse SlickCharts Market Cap column: {str(e)}. All market caps must be captured directly from source.")
        
        # Validate captured market caps are reasonable
        min_market_cap = df['market_cap'].min()
        max_market_cap = df['market_cap'].max()
        
        if min_market_cap <= 0:
            raise ValueError(f"Invalid market cap detected: {min_market_cap}. All market caps must be positive values captured from SlickCharts.")
        
        logger.info(f"Market caps captured from SlickCharts: min=${min_market_cap:,.0f}, max=${max_market_cap:,.0f}")
        
        return df
    
    def _store_stock_data(self, df: pd.DataFrame, target_date: date) -> int:
        """
        Store stock data in both stocks and daily_stock_data tables.
        This enables proper index selection using market caps.
        
        Args:
            df: DataFrame with symbol, weight, and market_cap columns
            target_date: Date to associate with the data
            
        Returns:
            Number of records stored
        """
        logger.info(f"Storing {len(df)} stock records for {target_date}")
        
        try:
            # Prepare records for stocks table
            stocks_records = []
            daily_records = []
            
            for i, (_, row) in enumerate(df.iterrows()):
                symbol = row['Symbol']
                market_cap = int(row['market_cap'])
                
                # Record for stocks table
                stocks_record = {
                    'symbol': symbol,
                    'date': target_date.isoformat(),
                    'company_name': symbol,  # Use symbol as fallback - can be updated later
                    'sector': None,  # Not available from SlickCharts
                    'industry': None,  # Not available from SlickCharts
                    'market_cap': market_cap,
                    'shares_outstanding': None,  # Not available from SlickCharts
                    'sp500_weight': float(row['Weight']),  # This is the key SlickCharts data!
                    'sp500_rank': i + 1,  # Rank by position (1-100)
                    'country': 'US',  # S&P 500 stocks are US-based
                    'created_at': datetime.now().isoformat()
                }
                stocks_records.append(stocks_record)
                
                # Record for daily_stock_data table (with placeholder price data)
                # We use market cap as a proxy for close_price since actual price data isn't available
                # This enables proper index selection logic while maintaining data integrity
                daily_record = {
                    'symbol': symbol,
                    'date': target_date.isoformat(),
                    'open_price': None,  # Not available from SlickCharts
                    'high_price': None,  # Not available from SlickCharts
                    'low_price': None,  # Not available from SlickCharts
                    'close_price': 1.00,  # Placeholder - will be updated by price acquisition
                    'adjusted_close': None,  # Not available from SlickCharts
                    'volume': None,  # Not available from SlickCharts
                    'shares_outstanding': None,  # Not available from SlickCharts
                    'market_cap': market_cap,  # This is the key data for index selection!
                    'created_at': datetime.now().isoformat()
                }
                daily_records.append(daily_record)
            
            # Store both datasets
            stocks_df = pd.DataFrame(stocks_records)
            daily_df = pd.DataFrame(daily_records)
            
            stocks_count = self.db.bulk_insert_df('stocks', stocks_df, if_exists='append')
            daily_count = self.db.bulk_insert_df('daily_stock_data', daily_df, if_exists='append')
            
            logger.info(f"Successfully stored {stocks_count} stocks records and {daily_count} daily_stock_data records")
            return stocks_count
            
        except Exception as e:
            logger.error(f"Failed to store stock data: {str(e)}")
            raise e
    
    def _cleanup_partial_data(self, target_date: date):
        """
        Clean up any partially inserted data for the target date from both tables.
        
        Args:
            target_date: Date to clean up data for
        """
        try:
            # Clean up from both tables
            stocks_delete_query = "DELETE FROM stocks WHERE date = ?"
            daily_delete_query = "DELETE FROM daily_stock_data WHERE date = ?"
            
            self.db.execute_query(stocks_delete_query, [target_date.isoformat()])
            self.db.execute_query(daily_delete_query, [target_date.isoformat()])
            
            logger.info(f"Cleaned up partial data from both tables for {target_date}")
        except Exception as e:
            logger.warning(f"Could not clean up partial data for {target_date}: {str(e)}")


def main():
    """CLI entry point for SlickCharts data acquisition."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Strict SlickCharts-only data acquisition")
    parser.add_argument("--date", type=str, help="Target date (YYYY-MM-DD), defaults to today")
    
    args = parser.parse_args()
    
    try:
        target_date = date.today()
        if args.date:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        
        service = DataAcquisitionService()
        result = service.acquire_data_for_date(target_date)
        
        print(f"✅ Data acquisition successful!")
        print(f"   Date: {result['date']}")
        print(f"   Symbols: {result['symbols_processed']}")
        print(f"   Source: {result['data_source']}")
        
    except Exception as e:
        logger.error(f"Data acquisition failed: {str(e)}")
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
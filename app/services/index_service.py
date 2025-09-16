"""
Index construction service for equal-weighted index logic.
Handles the core business logic for building and managing the equal-weighted stock index.
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

import pandas as pd
from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db
from app.core.cache import CacheManager, get_cache, CacheKeys

logger = logging.getLogger(__name__)


class IndexConstructionService:
    """Service for constructing and managing the equal-weighted stock index."""
    
    def __init__(self, db: DatabaseManager = None, cache: CacheManager = None):
        self.settings = get_settings()
        # Dependency injection allows for testing with mock dependencies
        # Default to production instances if not provided
        self.db = db or get_db()
        self.cache = cache or get_cache()
        
    async def build_index_for_date_range(
        self, 
        start_date: date, 
        end_date: date
    ) -> Dict:
        """
        Build the equal-weighted index for a date range.
        Simplified - no force rebuild option.
        
        Args:
            start_date: Start date for index construction
            end_date: End date for index construction
            
        Returns:
            Dictionary with construction results
        """
        logger.info(
            f"Building index for date range: {start_date} to {end_date}"
        )
        
        dates_processed = []
        compositions_created = 0
        performance_records_created = 0
        changes_detected = 0
        
        # Use pandas business days to exclude weekends and holidays
        # Financial markets are closed on these days, so no index calculation needed
        business_days = [d.date() for d in pd.bdate_range(start=start_date, end=end_date)]
        
        # Track state between dates for performance calculation and change detection
        previous_composition = None
        previous_cumulative_return = None
        
        for current_date in business_days:
            try:
                logger.info(f"Processing date: {current_date}")
                
                # Skip existing data to avoid duplicate work
                # Simplified approach - always skip if data exists
                if self._index_data_exists(current_date):
                    logger.info(f"Index data already exists, skipping date: {current_date}")
                    # Load existing data to maintain continuity for next day's calculations
                    existing_composition = self._load_existing_composition(current_date)
                    existing_performance = self._load_existing_performance(current_date)
                    
                    if existing_composition is not None:
                        previous_composition = existing_composition
                    if existing_performance is not None:
                        previous_cumulative_return = float(existing_performance['cumulative_return']) if existing_performance['cumulative_return'] else 0.0
                    
                    dates_processed.append(current_date.isoformat())
                    continue
                
                # Core business logic: build daily composition from market cap rankings
                composition_result = await self._build_composition_for_date(current_date)
                if not composition_result['success']:
                    logger.warning(f"Failed to build composition for date: {current_date}")
                    continue
                
                current_composition = composition_result['composition']
                compositions_created += 1
                
                # Track composition changes for rebalancing analysis
                # Essential for understanding index turnover and transaction costs
                if previous_composition is not None:
                    changes = self._detect_composition_changes(
                        previous_composition, current_composition, current_date
                    )
                    changes_detected += len(changes)
                    
                    # Persist changes for historical analysis and reporting
                    if changes:
                        self._store_composition_changes(changes)
                
                # Calculate index performance
                performance_result = self._calculate_index_performance(current_composition, current_date)
                
                if performance_result['success']:
                    performance_records_created += 1
                    previous_cumulative_return = float(performance_result['cumulative_return'])
                
                # Update for next iteration
                previous_composition = current_composition
                dates_processed.append(current_date.isoformat())
                
                logger.info(
                    f"Completed date processing: {current_date}, "
                    f"composition_size={len(current_composition)}, "
                    f"cumulative_return={previous_cumulative_return}"
                )
                
            except Exception as e:
                logger.error(f"Failed to process date {current_date}: {str(e)}")
                continue
        
        # Clear related caches
        self._invalidate_caches(start_date, end_date)
        
        result = {
            "success": True,
            "dates_processed": dates_processed,
            "compositions_created": compositions_created,
            "performance_records_created": performance_records_created,
            "changes_detected": changes_detected
        }
        
        logger.info(f"Index building completed: {result}")
        return result
    
    async def _build_composition_for_date(self, target_date: date) -> Dict:
        """
        Build the equal-weighted index composition for a specific date.
        
        METHODOLOGY:
        1. Get ALL available stocks with market cap and price data for the date
        2. Rank by market cap (largest to smallest) 
        3. Select TOP 100 stocks by market cap
        4. Assign equal weight (1/100 = 1%) to each stock
        5. Calculate shares needed for equal dollar weighting
        
        Args:
            target_date: Date to build composition for
            
        Returns:
            Dictionary with composition building results
        """
        logger.info(f"Building composition for date: {target_date}")
        
        try:
            # Rank stocks by market cap - the core methodology for equal-weight index
            # Market cap ranking ensures we're selecting the largest, most liquid companies
            top_stocks = self._get_top_stocks_for_date(target_date)
            
            # Data quality check - need sufficient stocks to maintain index integrity
            if len(top_stocks) < self.settings.top_stocks_count:
                logger.warning(
                    f"Insufficient stocks available for {target_date}: "
                    f"available={len(top_stocks)}, required={self.settings.top_stocks_count}"
                )
                return {"success": False, "error": "Insufficient stock data"}
            
            # Select exactly top N to maintain consistent index composition size
            selected_stocks = top_stocks.head(self.settings.top_stocks_count)
            
            # Total notional value determines the scale of the index
            # Maintains continuity with previous day's closing value
            total_index_value = self._calculate_total_index_value(target_date)
            
            # Equal weighting is the key differentiator from market-cap weighted indices
            # Each stock gets exactly 1/N weight regardless of market cap
            equal_weight = Decimal('1.0') / Decimal(str(self.settings.top_stocks_count))
            equal_notional_value = total_index_value / self.settings.top_stocks_count
            
            composition_records = []
            
            for idx, row in selected_stocks.iterrows():
                symbol = row['symbol']
                price = Decimal(str(row['close_price']))
                market_cap = Decimal(str(row['market_cap']))
                rank = idx + 1  # Rank by market cap ordering (1-based)
                
                # Calculate fractional shares needed to achieve equal dollar weighting
                # This is the core equal-weight calculation: same $ amount ÷ stock price
                shares_in_index = equal_notional_value / price
                
                # Store complete composition record for analysis and rebalancing
                composition_record = {
                    'date': target_date,
                    'symbol': symbol,
                    'rank_by_market_cap': rank,     # Ranking used for selection
                    'market_cap': market_cap,       # Size metric for analysis
                    'weight': equal_weight,         # Equal weight (1/N)
                    'price': price,                 # Price used for calculation
                    'shares_in_index': shares_in_index,  # Fractional shares held
                    'notional_value': equal_notional_value,  # Dollar amount per stock
                    'created_at': pd.Timestamp.now()  # Timestamp for record creation
                }
                
                composition_records.append(composition_record)
            
            # Store composition in database
            composition_df = pd.DataFrame(composition_records)
            self.db.bulk_insert_df('index_compositions', composition_df, if_exists='append')
            
            logger.info(
                f"Composition built successfully for {target_date}: "
                f"stocks_count={len(composition_records)}, total_notional={total_index_value}"
            )
            
            return {
                "success": True,
                "composition": composition_records,
                "total_notional_value": float(total_index_value)
            }
            
        except Exception as e:
            logger.error(f"Failed to build composition for {target_date}: {str(e)}")
            return {"success": False, "error": str(e)}
    
    def _get_top_stocks_for_date(self, target_date: date) -> pd.DataFrame:
        """
        Get top stocks by market cap for equal-weight index composition.
        
        SELECTION CRITERIA:
        1. Must have market cap > 0 (valid market cap data)
        2. Must have close price > 0 (valid price data) 
        3. Must have S&P 500 rank (be in S&P 500 universe)
        4. Sorted by market cap descending (largest first)
        
        Args:
            target_date: Date to get stocks for
            
        Returns:
            DataFrame with stock data sorted by market cap descending
        """
        # Get more stocks than needed in case some are filtered out
        limit = self.settings.top_stocks_count * 2

        # Query to get stock metadata and daily price data for the specific date
        # Uses exact date matching and selects top stocks by market cap descending
        query = f"""
        SELECT 
            s.symbol,
            s.date,
            s.market_cap,
            s.sp500_rank,
            s.sp500_weight,
            d.close_price,
            d.volume
        FROM stocks s
        JOIN daily_stock_data d ON s.symbol = d.symbol AND s.date = d.date
        WHERE s.date = '{target_date.isoformat()}'
          AND s.market_cap > 0
          AND d.close_price > 0
          AND s.sp500_rank IS NOT NULL
        ORDER BY s.market_cap DESC
        LIMIT {limit}
        """
        
        result = self.db.execute_query(query)
        
        if not result:
            logger.warning(f"No stock data found for date: {target_date}")
            return pd.DataFrame()
        
        df = pd.DataFrame(result)
        
        # Additional filtering
        df = df[
            (df['market_cap'] > 0) & 
            (df['close_price'] > 0)
        ].copy()
        
        logger.info(
            f"Retrieved stocks for {target_date}: {len(df)} stocks found, "
            f"date_range={df['date'].min()} to {df['date'].max() if len(df) > 0 else 'N/A'}"
        )
        
        return df.reset_index(drop=True)
    
    def _calculate_total_index_value(self, target_date: date) -> Decimal:
        """
        Calculate the total index value for equal weighting using cumulative returns.
        
        Args:
            target_date: Date to calculate for
            
        Returns:
            Total index value based on cumulative returns
        """
        # For the first date, use the initial index value from settings
        if not self._has_previous_performance(target_date):
            return Decimal(str(self.settings.initial_index_value))
        
        # For subsequent dates, calculate index value from cumulative return
        previous_performance = self._get_previous_performance(target_date)
        if previous_performance and previous_performance['cumulative_return'] is not None:
            cumulative_return = float(previous_performance['cumulative_return']) / 100  # Convert from percentage
            current_index_value = Decimal(str(self.settings.initial_index_value)) * (1 + Decimal(str(cumulative_return)))
            return current_index_value
        
        # Fallback to initial value
        return Decimal(str(self.settings.initial_index_value))
    
    def _calculate_index_performance(
        self,
        composition: List[Dict],
        current_date: date
    ) -> Dict:
        """
        Calculate equal-weighted index performance using individual stock returns.
        
        METHODOLOGY:
        1. Get top 100 stocks by market cap from composition
        2. Calculate individual stock return: (current_price / prev_price) - 1
        3. Daily index return = Average of all 100 individual stock returns
        4. Equal weighting means each stock contributes 1/100 = 1% to the index
        
        Args:
            composition: Current index composition (top 100 by market cap)
            current_date: Date of performance calculation
            
        Returns:
            Dictionary with performance calculation results
        """
        try:
            # Get list of symbols in current composition
            symbols = [stock['symbol'] for stock in composition]
            symbols_str = "', '".join(symbols)
            
            # Query to calculate equal-weighted daily return
            # This gets the average return of all stocks in the index
            query = f"""
            WITH 
            -- Get previous day's closing prices for the same symbols
            prev_day AS (
                SELECT d1.symbol, d1.close_price as prev_close
                FROM daily_stock_data d1
                WHERE d1.symbol IN ('{symbols_str}')
                  AND d1.date = (
                    SELECT MAX(d2.date) 
                    FROM daily_stock_data d2 
                    WHERE d2.date < '{current_date.isoformat()}'
                      AND d2.symbol = d1.symbol
                  )
            ),
            -- Get current day's closing prices
            current_day AS (
                SELECT d.symbol, d.close_price as current_close
                FROM daily_stock_data d
                WHERE d.symbol IN ('{symbols_str}')
                  AND d.date = '{current_date.isoformat()}'
            ),
            -- Calculate individual stock returns
            stock_returns AS (
                SELECT 
                    c.symbol,
                    ((c.current_close / p.prev_close) - 1) * 100 as stock_return
                FROM current_day c
                JOIN prev_day p ON c.symbol = p.symbol
                WHERE p.prev_close > 0 AND c.current_close > 0
            ),
            -- Calculate equal-weighted average return and count
            daily_return_calc AS (
                SELECT 
                    AVG(stock_return) as daily_return_pct,
                    COUNT(*) as n_stocks
                FROM stock_returns
            ),
            -- Get previous cumulative return
            prev_performance AS (
                SELECT cumulative_return as prev_cum_return
                FROM index_performance 
                WHERE date < '{current_date.isoformat()}'
                ORDER BY date DESC 
                LIMIT 1
            )
            SELECT 
                dr.daily_return_pct as daily_return,
                dr.n_stocks as stock_count,
                CASE 
                    WHEN pp.prev_cum_return IS NOT NULL THEN
                        -- Multiplicative cumulative return: (1 + prev_cum_return/100) * (1 + daily_return/100) - 1
                        ((1.0 + pp.prev_cum_return / 100.0) * (1.0 + dr.daily_return_pct / 100.0) - 1.0) * 100.0
                    ELSE dr.daily_return_pct
                END as cumulative_return
            FROM daily_return_calc dr
            LEFT JOIN prev_performance pp ON 1=1
            """
            
            result = self.db.execute_query(query)
            
            if not result:
                raise ValueError("Failed to calculate performance metrics")
            
            perf_data = result[0]
            daily_return = perf_data['daily_return']
            cumulative_return = perf_data['cumulative_return']
            stock_count = int(perf_data['stock_count'])
            
            # STRICT VALIDATION: Must have exactly 100 stocks with previous day prices
            if stock_count != 100:
                raise ValueError(f"Equal-weight index requires exactly 100 stocks with previous day prices. Found {stock_count} stocks.")
            
            # Create simplified performance record
            performance_record = {
                'date': current_date,
                'daily_return': daily_return,
                'cumulative_return': cumulative_return,
                'created_at': pd.Timestamp.now()
            }
            
            # Store in database using single insert
            performance_df = pd.DataFrame([performance_record])
            self.db.bulk_insert_df('index_performance', performance_df, if_exists='append')
            
            logger.info(
                f"Performance calculated for {current_date}: "
                f"daily_return={float(daily_return) if daily_return else None}, "
                f"cumulative_return={float(cumulative_return)}"
            )
            
            return {
                "success": True,
                "daily_return": daily_return,
                "cumulative_return": cumulative_return,
                "performance_record": performance_record
            }
            
        except Exception as e:
            logger.error(f"Failed to calculate performance for {current_date}: {str(e)}")
            return {"success": False, "error": str(e)}
    
    def _detect_composition_changes(
        self, 
        previous_composition: List[Dict], 
        current_composition: List[Dict], 
        current_date: date
    ) -> List[Dict]:
        """
        Detect changes in index composition between two periods.
        
        Args:
            previous_composition: Previous period composition
            current_composition: Current period composition
            current_date: Date of current composition
            
        Returns:
            List of composition change records
        """
        try:
            # Convert to sets for easier comparison
            prev_symbols = {stock['symbol']: stock for stock in previous_composition}
            curr_symbols = {stock['symbol']: stock for stock in current_composition}
            
            prev_set = set(prev_symbols.keys())
            curr_set = set(curr_symbols.keys())
            
            # Find entering and exiting stocks
            entering_stocks = curr_set - prev_set
            exiting_stocks = prev_set - curr_set
            
            changes = []
            
            # Record exiting stocks
            for symbol in exiting_stocks:
                stock = prev_symbols[symbol]
                changes.append({
                    'date': current_date,
                    'symbol': symbol,
                    'action': 'EXIT',
                    'previous_rank': stock['rank_by_market_cap'],
                    'new_rank': None,
                    'market_cap': stock['market_cap'],
                    'replaced_symbol': None,  # Will be filled later
                    'reason': 'Dropped out of top 100 by market cap'
                })
            
            # Record entering stocks
            for symbol in entering_stocks:
                stock = curr_symbols[symbol]
                changes.append({
                    'date': current_date,
                    'symbol': symbol,
                    'action': 'ENTER',
                    'previous_rank': None,
                    'new_rank': stock['rank_by_market_cap'],
                    'market_cap': stock['market_cap'],
                    'replaced_symbol': None,  # Will be filled later
                    'reason': 'Entered top 100 by market cap'
                })
            
            # Try to match entering and exiting stocks
            for enter_change in [c for c in changes if c['action'] == 'ENTER']:
                for exit_change in [c for c in changes if c['action'] == 'EXIT']:
                    if exit_change['replaced_symbol'] is None:
                        enter_change['replaced_symbol'] = exit_change['symbol']
                        exit_change['replaced_symbol'] = enter_change['symbol']
                        break
            
            logger.info(
                f"Composition changes detected for {current_date}: "
                f"entering={len(entering_stocks)}, exiting={len(exiting_stocks)}, "
                f"total_changes={len(changes)}"
            )
            
            return changes
            
        except Exception as e:
            logger.error(f"Failed to detect composition changes for {current_date}: {str(e)}")
            return []
    
    def _store_composition_changes(self, changes: List[Dict]) -> None:
        """Store composition changes in the database."""
        if changes:
            changes_df = pd.DataFrame(changes)
            self.db.bulk_insert_df('composition_changes', changes_df, if_exists='append')
            logger.info("Stored composition changes", count=len(changes))
    
    
    def _index_data_exists(self, target_date: date) -> bool:
        """Check if index data already exists for a date."""
        try:
            query = f"SELECT COUNT(*) as count FROM index_performance WHERE date = '{target_date.isoformat()}'"
            result = self.db.execute_query(query)
            return result[0]['count'] > 0
        except:
            return False
    
    def _load_existing_composition(self, target_date: date) -> Optional[List[Dict]]:
        """Load existing composition for a date."""
        try:
            query = f"""
            SELECT * FROM index_compositions 
            WHERE date = '{target_date.isoformat()}' 
            ORDER BY rank_by_market_cap
            """
            result = self.db.execute_query(query)
            return result if result else None
        except:
            return None
    
    def _load_existing_performance(self, target_date: date) -> Optional[Dict]:
        """Load existing performance for a date."""
        try:
            query = f"SELECT * FROM index_performance WHERE date = '{target_date.isoformat()}'"
            result = self.db.execute_query(query)
            return result[0] if result else None
        except:
            return None
    
    def _has_previous_performance(self, current_date: date) -> bool:
        """Check if there's a previous performance record before the current date."""
        try:
            query = f"""
            SELECT COUNT(*) as count 
            FROM index_performance 
            WHERE date < '{current_date.isoformat()}'
            """
            result = self.db.execute_query(query)
            return result[0]['count'] > 0
        except:
            return False
    
    def _get_previous_performance(self, current_date: date) -> Optional[Dict]:
        """Get the most recent performance record before the current date."""
        try:
            query = f"""
            SELECT * FROM index_performance 
            WHERE date < '{current_date.isoformat()}' 
            ORDER BY date DESC 
            LIMIT 1
            """
            result = self.db.execute_query(query)
            return result[0] if result else None
        except:
            return None
    
    def _invalidate_caches(self, start_date: date, end_date: date) -> None:
        """Invalidate related caches after index construction."""
        try:
            CacheKeys.invalidate_date_range(
                start_date.isoformat(), 
                end_date.isoformat()
            )
            logger.info(f"Invalidated caches for date range {start_date} to {end_date}")
        except Exception as e:
            logger.warning("Failed to invalidate caches", error=str(e))

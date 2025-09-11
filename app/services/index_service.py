"""
Index construction service for equal-weighted index logic.
Handles the core business logic for building and managing the equal-weighted stock index.
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

import pandas as pd
import structlog
from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db
from app.core.cache import CacheManager, get_cache, CacheKeys

logger = structlog.get_logger(__name__)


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
        end_date: date, 
        force_rebuild: bool = False
    ) -> Dict:
        """
        Build the equal-weighted index for a date range.
        
        Args:
            start_date: Start date for index construction
            end_date: End date for index construction  
            force_rebuild: Whether to rebuild existing data
            
        Returns:
            Dictionary with construction results
        """
        logger.info(
            "Building index for date range",
            start_date=start_date,
            end_date=end_date,
            force_rebuild=force_rebuild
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
        previous_index_value = None
        
        for current_date in business_days:
            try:
                logger.info("Processing date", date=current_date)
                
                # Skip existing data unless explicitly rebuilding to avoid duplicate work
                # Critical for incremental updates and data consistency
                if not force_rebuild and self._index_data_exists(current_date):
                    logger.info("Index data already exists, skipping", date=current_date)
                    # Load existing data to maintain continuity for next day's calculations
                    existing_composition = self._load_existing_composition(current_date)
                    existing_performance = self._load_existing_performance(current_date)
                    
                    if existing_composition is not None:
                        previous_composition = existing_composition
                    if existing_performance is not None:
                        previous_index_value = float(existing_performance['index_value'])
                    
                    dates_processed.append(current_date.isoformat())
                    continue
                
                # Core business logic: build daily composition from market cap rankings
                composition_result = await self._build_composition_for_date(current_date)
                if not composition_result['success']:
                    logger.warning("Failed to build composition", date=current_date)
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
                performance_result = self._calculate_index_performance(
                    current_composition,
                    current_date,
                    previous_index_value
                )
                
                if performance_result['success']:
                    performance_records_created += 1
                    previous_index_value = float(performance_result['index_value'])
                
                # Update for next iteration
                previous_composition = current_composition
                dates_processed.append(current_date.isoformat())
                
                logger.info(
                    "Completed date processing",
                    date=current_date,
                    composition_size=len(current_composition),
                    index_value=previous_index_value
                )
                
            except Exception as e:
                logger.error("Failed to process date", date=current_date, error=str(e))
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
        
        logger.info("Index building completed", result=result)
        return result
    
    async def _build_composition_for_date(self, target_date: date) -> Dict:
        """
        Build the equal-weighted composition for a specific date.
        
        Args:
            target_date: Date to build composition for
            
        Returns:
            Dictionary with composition building results
        """
        logger.info("Building composition", date=target_date)
        
        try:
            # Rank stocks by market cap - the core methodology for equal-weight index
            # Market cap ranking ensures we're selecting the largest, most liquid companies
            top_stocks = self._get_top_stocks_for_date(target_date)
            
            # Data quality check - need sufficient stocks to maintain index integrity
            if len(top_stocks) < self.settings.top_stocks_count:
                logger.warning(
                    "Insufficient stocks available",
                    date=target_date,
                    available=len(top_stocks),
                    required=self.settings.top_stocks_count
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
                rank = idx + 1  # 1-based ranking
                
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
                    'notional_value': equal_notional_value  # Dollar amount per stock
                }
                
                composition_records.append(composition_record)
            
            # Store composition in database
            composition_df = pd.DataFrame(composition_records)
            self.db.bulk_insert_df('index_compositions', composition_df, if_exists='append')
            
            logger.info(
                "Composition built successfully",
                date=target_date,
                stocks_count=len(composition_records),
                total_notional=total_index_value
            )
            
            return {
                "success": True,
                "composition": composition_records,
                "total_notional_value": float(total_index_value)
            }
            
        except Exception as e:
            logger.error("Failed to build composition", date=target_date, error=str(e))
            return {"success": False, "error": str(e)}
    
    def _get_top_stocks_for_date(self, target_date: date) -> pd.DataFrame:
        """
        Get top stocks by market cap for a specific date.
        
        Args:
            target_date: Date to get stocks for
            
        Returns:
            DataFrame with stock data sorted by market cap
        """
        # Query to get stock data for the date, with fallback to closest previous date
        query = """
        WITH date_filtered AS (
            SELECT 
                symbol,
                date,
                close_price,
                market_cap,
                ROW_NUMBER() OVER (
                    PARTITION BY symbol 
                    ORDER BY date DESC
                ) as rn
            FROM daily_stock_data 
            WHERE date <= ?
              AND market_cap > 0
              AND close_price > 0
        )
        SELECT 
            symbol,
            date,
            close_price,
            market_cap
        FROM date_filtered 
        WHERE rn = 1
        ORDER BY market_cap DESC
        LIMIT ?
        """
        
        # Get more stocks than needed in case some are filtered out
        limit = self.settings.top_stocks_count * 2
        
        result = self.db.execute_query(
            query, 
            [target_date.isoformat(), limit]
        )
        
        if not result:
            logger.warning("No stock data found", date=target_date)
            return pd.DataFrame()
        
        df = pd.DataFrame(result)
        
        # Additional filtering
        df = df[
            (df['market_cap'] > 0) & 
            (df['close_price'] > 0)
        ].copy()
        
        logger.info(
            "Retrieved stocks for date",
            date=target_date,
            stocks_found=len(df),
            date_range=f"{df['date'].min()} to {df['date'].max()}" if len(df) > 0 else "N/A"
        )
        
        return df.reset_index(drop=True)
    
    def _calculate_total_index_value(self, target_date: date) -> Decimal:
        """
        Calculate the total index value for equal weighting.
        
        Args:
            target_date: Date to calculate for
            
        Returns:
            Total index value
        """
        # For the first date, use the initial index value from settings
        if not self._has_previous_index_value(target_date):
            return Decimal(str(self.settings.initial_index_value))
        
        # For subsequent dates, get the previous index value and apply returns
        previous_performance = self._get_previous_performance(target_date)
        if previous_performance:
            return Decimal(str(previous_performance['index_value']))
        
        # Fallback to initial value
        return Decimal(str(self.settings.initial_index_value))
    
    def _calculate_index_performance(
        self, 
        composition: List[Dict], 
        current_date: date, 
        previous_index_value: Optional[float]
    ) -> Dict:
        """
        Calculate index performance metrics.
        
        Args:
            composition: Current index composition
            current_date: Date of performance calculation
            previous_index_value: Previous day's index value
            
        Returns:
            Dictionary with performance calculation results
        """
        try:
            # Calculate current index value
            total_notional_value = sum(
                float(stock['notional_value']) for stock in composition
            )
            current_index_value = Decimal(str(total_notional_value))
            
            # Calculate returns
            daily_return = None
            cumulative_return = None
            
            if previous_index_value is not None:
                prev_value = Decimal(str(previous_index_value))
                daily_return = (current_index_value / prev_value - 1) * 100
            
            # Calculate cumulative return from inception
            initial_value = Decimal(str(self.settings.initial_index_value))
            cumulative_return = (current_index_value / initial_value - 1) * 100
            
            # Calculate total market cap
            total_market_cap = sum(
                float(stock['market_cap']) for stock in composition
            )
            
            # Calculate volatility (rolling 30-day if we have enough data)
            volatility = self._calculate_volatility(current_date)
            
            # Create performance record
            performance_record = {
                'date': current_date,
                'index_value': current_index_value,
                'daily_return': daily_return,
                'cumulative_return': cumulative_return,
                'total_market_cap': Decimal(str(total_market_cap)),
                'total_notional_value': current_index_value,
                'number_of_stocks': len(composition),
                'volatility': volatility
            }
            
            # Store in database
            performance_df = pd.DataFrame([performance_record])
            self.db.bulk_insert_df('index_performance', performance_df, if_exists='append')
            
            logger.info(
                "Performance calculated",
                date=current_date,
                index_value=float(current_index_value),
                daily_return=float(daily_return) if daily_return else None
            )
            
            return {
                "success": True,
                "index_value": current_index_value,
                "daily_return": daily_return,
                "performance_record": performance_record
            }
            
        except Exception as e:
            logger.error("Failed to calculate performance", date=current_date, error=str(e))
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
                "Composition changes detected",
                date=current_date,
                entering=len(entering_stocks),
                exiting=len(exiting_stocks),
                total_changes=len(changes)
            )
            
            return changes
            
        except Exception as e:
            logger.error("Failed to detect composition changes", date=current_date, error=str(e))
            return []
    
    def _store_composition_changes(self, changes: List[Dict]) -> None:
        """Store composition changes in the database."""
        if changes:
            changes_df = pd.DataFrame(changes)
            self.db.bulk_insert_df('composition_changes', changes_df, if_exists='append')
            logger.info("Stored composition changes", count=len(changes))
    
    def _calculate_volatility(self, current_date: date, window: int = 30) -> Optional[Decimal]:
        """
        Calculate rolling volatility for the index.
        
        Args:
            current_date: Current date
            window: Rolling window size in days
            
        Returns:
            Annualized volatility or None if insufficient data
        """
        try:
            query = """
            SELECT daily_return
            FROM index_performance 
            WHERE date <= ? 
              AND daily_return IS NOT NULL
            ORDER BY date DESC
            LIMIT ?
            """
            
            result = self.db.execute_query(query, [current_date.isoformat(), window])
            
            if len(result) < window:
                return None
            
            returns = [float(row['daily_return']) / 100 for row in result]  # Convert to decimal
            returns_series = pd.Series(returns)
            
            # Calculate annualized volatility (assuming 252 trading days)
            daily_vol = returns_series.std()
            annual_vol = daily_vol * (252 ** 0.5) * 100  # Convert back to percentage
            
            return Decimal(str(round(annual_vol, 6)))
            
        except Exception as e:
            logger.error("Failed to calculate volatility", date=current_date, error=str(e))
            return None
    
    def _index_data_exists(self, target_date: date) -> bool:
        """Check if index data already exists for a date."""
        try:
            query = "SELECT COUNT(*) as count FROM index_performance WHERE date = ?"
            result = self.db.execute_query(query, [target_date.isoformat()])
            return result[0]['count'] > 0
        except:
            return False
    
    def _load_existing_composition(self, target_date: date) -> Optional[List[Dict]]:
        """Load existing composition for a date."""
        try:
            query = """
            SELECT * FROM index_compositions 
            WHERE date = ? 
            ORDER BY rank_by_market_cap
            """
            result = self.db.execute_query(query, [target_date.isoformat()])
            return result if result else None
        except:
            return None
    
    def _load_existing_performance(self, target_date: date) -> Optional[Dict]:
        """Load existing performance for a date."""
        try:
            query = "SELECT * FROM index_performance WHERE date = ?"
            result = self.db.execute_query(query, [target_date.isoformat()])
            return result[0] if result else None
        except:
            return None
    
    def _has_previous_index_value(self, current_date: date) -> bool:
        """Check if there's a previous index value before the current date."""
        try:
            query = """
            SELECT COUNT(*) as count 
            FROM index_performance 
            WHERE date < ?
            """
            result = self.db.execute_query(query, [current_date.isoformat()])
            return result[0]['count'] > 0
        except:
            return False
    
    def _get_previous_performance(self, current_date: date) -> Optional[Dict]:
        """Get the most recent performance record before the current date."""
        try:
            query = """
            SELECT * FROM index_performance 
            WHERE date < ? 
            ORDER BY date DESC 
            LIMIT 1
            """
            result = self.db.execute_query(query, [current_date.isoformat()])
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
            logger.info("Invalidated caches for date range", start_date=start_date, end_date=end_date)
        except Exception as e:
            logger.warning("Failed to invalidate caches", error=str(e))

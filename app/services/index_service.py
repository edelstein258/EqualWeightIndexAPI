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
                
                # Core business logic: build daily composition, changes, and performance using CTE
                construction_result = await self._build_index_with_cte(current_date)
                if not construction_result['success']:
                    logger.warning(f"Failed to build index for date: {current_date}")
                    continue
                
                current_composition = construction_result['composition']
                compositions_created += 1
                
                # Track composition changes
                changes_detected += len(construction_result.get('changes', []))
                
                # Track performance
                if construction_result.get('performance'):
                    performance_records_created += 1
                    previous_cumulative_return = float(construction_result['performance']['cumulative_return'])
                
                # Update for next iteration
                previous_composition = current_composition
                dates_processed.append(current_date.isoformat())
                
                logger.info(
                    f"Completed date processing: {current_date}, "
                    f"composition_size={len(current_composition)}, "
                    f"cumulative_return={previous_cumulative_return}"
                )
                
            except Exception as e:
                logger.error(
                    f"Failed to process date {current_date}: {str(e)}", 
                    extra={
                        'date': current_date.isoformat(),
                        'error_type': type(e).__name__,
                        'error_details': str(e),
                        'operation': 'date_processing',
                        'compositions_created_so_far': compositions_created,
                        'dates_processed_so_far': len(dates_processed)
                    }
                )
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
    
    
    def _get_top_stocks_for_date(self, target_date: date) -> pd.DataFrame:
        """
        Get top stocks by market cap for equal-weight index composition.
        
        UPDATED METHODOLOGY:
        - Now uses daily_stock_data table directly (stocks table no longer exists)
        - Uses CTE for better performance and clarity
        - Selects top stocks based on market cap ranking for that specific date
        
        SELECTION CRITERIA:
        1. Must have market cap > 0 (valid market cap data)
        2. Must have close price > 0 (valid price data)
        3. Must have volume > 0 (liquidity filter)
        4. Sorted by market cap descending (largest first)
        
        Args:
            target_date: Date to get stocks for
            
        Returns:
            DataFrame with stock data sorted by market cap descending
        """
        # Query using CTE to rank stocks by market cap for the target date
        query = f"""
        WITH ranked_stocks AS (
            SELECT 
                symbol,
                date,
                market_cap,
                close_price,
                volume,
                company_name,
                sector,
                industry,
                ROW_NUMBER() OVER (ORDER BY market_cap DESC) as market_cap_rank
            FROM daily_stock_data
            WHERE date = '{target_date.isoformat()}'
              AND market_cap > 0
              AND close_price > 0
              AND volume > 0
        )
        SELECT 
            symbol,
            date,
            market_cap,
            close_price,
            volume,
            company_name,
            sector,
            industry,
            market_cap_rank
        FROM ranked_stocks
        WHERE market_cap_rank <= {self.settings.top_stocks_count * 2}  -- Get extra for safety
        ORDER BY market_cap_rank
        """
        
        try:
            logger.debug(f"Executing CTE stock ranking query for {target_date}")
            result = self.db.execute_query(query)
            
            if not result:
                logger.warning(
                    f"No stock data found for date: {target_date}",
                    extra={
                        'date': target_date.isoformat(),
                        'operation': 'stock_ranking_cte',
                        'query_type': 'top_stocks_selection',
                        'expected_count': self.settings.top_stocks_count * 2
                    }
                )
                return pd.DataFrame()
                
        except Exception as e:
            logger.error(
                f"CTE stock ranking query failed for {target_date}: {str(e)}",
                extra={
                    'date': target_date.isoformat(),
                    'operation': 'stock_ranking_cte',
                    'error_type': type(e).__name__,
                    'error_details': str(e),
                    'query_length': len(query),
                    'top_stocks_count': self.settings.top_stocks_count
                }
            )
            return pd.DataFrame()
        
        df = pd.DataFrame(result)
        
        logger.info(
            f"CTE stock ranking completed for {target_date}: {len(df)} stocks found, "
            f"market_cap_range=${df['market_cap'].iloc[0]/1e9:.1f}B to ${df['market_cap'].iloc[-1]/1e9:.1f}B",
            extra={
                'date': target_date.isoformat(),
                'operation': 'stock_ranking_cte_success',
                'stocks_found': len(df),
                'max_market_cap_billions': float(df['market_cap'].iloc[0]/1e9),
                'min_market_cap_billions': float(df['market_cap'].iloc[-1]/1e9),
                'query_execution_success': True
            }
        )
        
        return df.reset_index(drop=True)
    
    def _run_preflight_checks_for_cte(self, target_date: date) -> Dict:
        """Run pre-flight checks to ensure data availability before running complex CTEs."""
        try:
            # check if any data exists
            existence_query = f"SELECT COUNT(*) as count FROM daily_stock_data"
            existence_result = self.db.execute_query(existence_query)
            if existence_result[0]['count'] == 0:
                return {"success": False, "error": "No stock data available in daily_stock_data table."}

            previous_date_query = f"SELECT MAX(date) as prev_date FROM daily_stock_data WHERE date < '{target_date.isoformat()}'"
            prev_date_result = self.db.execute_query(previous_date_query)
            previous_date = prev_date_result[0]['prev_date'] if prev_date_result and prev_date_result[0]['prev_date'] else None

            if not previous_date:
                return {"success": False, "error": "No previous day's stock data found to compare against."}

            checks_query = f"""
            SELECT
                (SELECT COUNT(*) FROM daily_stock_data WHERE date = '{target_date.isoformat()}' AND market_cap > 0 AND close_price > 0 AND volume > 0) as current_day_count,
                (SELECT COUNT(*) FROM daily_stock_data WHERE date = '{previous_date}' AND market_cap > 0 AND close_price > 0 AND volume > 0) as previous_day_count
            """
            counts = self.db.execute_query(checks_query)[0]
            
            min_required = self.settings.top_stocks_count

            if counts['current_day_count'] < min_required:
                return {"success": False, "error": f"Insufficient valid stock data for target date {target_date}. Found {counts['current_day_count']} records, need at least {min_required}."}
            
            if counts['previous_day_count'] < min_required:
                logger.warning(f"Insufficient valid stock data for previous date {previous_date}. Found {counts['previous_day_count']}. Change detection may be incomplete.")

            logger.info(f"Pre-flight checks passed for {target_date}. Current date has {counts['current_day_count']} valid records, previous date has {counts['previous_day_count']}.")
            return {"success": True, "previous_date": previous_date}

        except Exception as e:
            logger.error(f"Pre-flight check query failed for {target_date}: {e}")
            return {"success": False, "error": f"Database error during pre-flight check: {str(e)}"}

    async def _build_index_with_cte(self, target_date: date) -> Dict:
        """
        Builds the index using a two-unit CTE approach with pre-flight checks.
        Unit 1: Ranks and selects top stocks.
        Unit 2: Calculates composition, performance, and changes.
        """
        try:
            # --- Pre-flight Check ---
            logger.info(f"Running pre-flight checks for CTE construction on {target_date}.")
            preflight_result = self._run_preflight_checks_for_cte(target_date)
            if not preflight_result['success']:
                logger.error(f"Pre-flight checks failed: {preflight_result['error']}", extra={'date': target_date.isoformat(), 'operation': 'preflight_check_failure'})
                return preflight_result
            
            previous_date = preflight_result['previous_date']

            # --- CTE Unit 1: Stock Ranking and Selection ---
            logger.info(f"Executing CTE Unit 1: Stock Ranking for {target_date} and {previous_date}")
            
            ranking_query = f"""
            WITH ranked_stocks AS (
                SELECT 
                    symbol, date, market_cap,
                    ROW_NUMBER() OVER (PARTITION BY date ORDER BY market_cap DESC) as market_cap_rank
                FROM daily_stock_data
                WHERE date IN ('{target_date.isoformat()}', '{previous_date}')
                  AND market_cap > 0 AND close_price > 0 AND volume > 0
            )
            SELECT symbol, date, market_cap_rank, market_cap
            FROM ranked_stocks
            WHERE market_cap_rank <= {self.settings.top_stocks_count}
            """
            ranking_result = self.db.execute_query(ranking_query)

            if not ranking_result:
                return {"success": False, "error": "CTE Unit 1 (Ranking) returned no data."}

            current_stocks = {r['symbol']: r for r in ranking_result if r['date'].isoformat() == target_date.isoformat()}
            previous_stocks = {r['symbol']: r for r in ranking_result if r['date'].isoformat() == previous_date}
            
            logger.info(f"CTE Unit 1 complete. Found {len(current_stocks)} stocks for current date and {len(previous_stocks)} for previous date.")

            if len(current_stocks) < self.settings.top_stocks_count:
                return {"success": False, "error": f"Insufficient top stocks found for {target_date}. Needed {self.settings.top_stocks_count}, found {len(current_stocks)}."}

            # --- CTE Unit 2: Composition, Performance, and Changes ---
            logger.info("Executing CTE Unit 2: Composition, Performance, and Change Calculation.")

            total_index_value = self._calculate_total_index_value(target_date)
            equal_weight = Decimal('1.0') / Decimal(str(self.settings.top_stocks_count))
            equal_notional_value = total_index_value / self.settings.top_stocks_count

            current_symbols_str = "','".join(current_stocks.keys())
            
            composition_query = f"""
            WITH current_top_100 AS (
                SELECT *, {float(equal_weight)} as weight, {float(equal_notional_value)} as notional_value
                FROM daily_stock_data 
                WHERE date = '{target_date.isoformat()}' AND symbol IN ('{current_symbols_str}')
            ),
            stock_returns AS (
                SELECT 
                    c.symbol,
                    ((c.close_price / p.close_price) - 1) * 100 as stock_return
                FROM current_top_100 c
                JOIN daily_stock_data p ON c.symbol = p.symbol
                WHERE p.date = '{previous_date}' AND p.close_price > 0
            ),
            current_index_performance AS (
                SELECT AVG(stock_return) as daily_return, COUNT(*) as stocks_with_returns
                FROM stock_returns WHERE stock_return IS NOT NULL
            ),
            previous_cumulative AS (
                SELECT cumulative_return as prev_cum_return FROM index_performance 
                WHERE date = '{previous_date}'
            )
            SELECT 
                c.symbol, c.market_cap, c.close_price, c.volume, c.company_name, c.sector, c.industry,
                c.weight, c.notional_value,
                c.notional_value / c.close_price as shares_in_index,
                ip.daily_return, ip.stocks_with_returns,
                CASE 
                    WHEN pc.prev_cum_return IS NOT NULL THEN
                        ((1.0 + pc.prev_cum_return / 100.0) * (1.0 + ip.daily_return / 100.0) - 1.0) * 100.0
                    ELSE ip.daily_return
                END as cumulative_return
            FROM current_top_100 c
            CROSS JOIN current_index_performance ip
            LEFT JOIN previous_cumulative pc ON 1=1
            """
            
            composition_result = self.db.execute_query(composition_query)
            if not composition_result:
                return {"success": False, "error": "CTE Unit 2 (Composition) returned no data."}

            # --- Process and Store Results ---
            composition_records, performance_data = self._process_composition_results(composition_result, target_date, current_stocks)
            
            changes = self._detect_composition_changes(current_stocks, previous_stocks)

            if composition_records:
                self.db.bulk_insert_df('index_compositions', pd.DataFrame(composition_records), if_exists='append')
            
            if performance_data and performance_data.get('stocks_with_returns', 0) >= self.settings.top_stocks_count:
                self._store_performance_data(performance_data, target_date)

            if changes:
                self._store_composition_changes_from_list(changes, target_date)
            
            logger.info("Successfully completed CTE-based index construction.", extra={'date': target_date.isoformat()})
            return {
                "success": True, "composition": composition_records, "changes": changes,
                "performance": performance_data, "total_notional_value": float(total_index_value)
            }
            
        except Exception as e:
            logger.error(f"Failed CTE-based index construction for {target_date}: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    def _store_composition_changes_from_list(self, changes: List[Dict], target_date: date) -> None:
        """
        Store composition changes from a list of change dictionaries.
        
        Args:
            changes: List of change dictionaries with symbol, rank, market_cap
            target_date: Date of the changes
        """
        if not changes:
            return
            
        change_records = []
        for change in changes:
            # Determine action based on rank presence
            action = 'ENTER' if change['rank'] else 'EXIT'
            
            change_record = {
                'date': target_date,
                'symbol': change['symbol'],
                'action': action,
                'new_rank': change['rank'] if action == 'ENTER' else None,
                'previous_rank': change['rank'] if action == 'EXIT' else None,
                'market_cap': change['market_cap'],
                'reason': f"Market cap ranking change on {target_date}",
                'created_at': pd.Timestamp.now()
            }
            change_records.append(change_record)
        
        if change_records:
            changes_df = pd.DataFrame(change_records)
            # Ensure schema alignment: table has 9 columns including replaced_symbol
            # and the order: date, symbol, action, previous_rank, new_rank, market_cap, replaced_symbol, reason, created_at
            if 'replaced_symbol' not in changes_df.columns:
                changes_df['replaced_symbol'] = None
            columns_order = [
                'date', 'symbol', 'action', 'previous_rank', 'new_rank',
                'market_cap', 'replaced_symbol', 'reason', 'created_at'
            ]
            changes_df = changes_df.reindex(columns=columns_order)
            self.db.bulk_insert_df('composition_changes', changes_df, if_exists='append')
            logger.info(
                f"Stored {len(change_records)} composition changes for {target_date}",
                extra={
                    'date': target_date.isoformat(),
                    'operation': 'composition_changes_storage',
                    'changes_stored': len(change_records),
                    'table_name': 'composition_changes',
                    'change_actions': [cr['action'] for cr in change_records]
                }
            )
    
    def _process_composition_results(
        self,
        composition_rows: List[Dict],
        target_date: date,
        current_stocks: Dict[str, Dict]
    ) -> Tuple[List[Dict], Dict]:
        """
        Transform raw composition query rows into index_compositions records and a single
        performance payload.
        
        Args:
            composition_rows: Rows returned from the CTE composition query
            target_date: The date being processed
            current_stocks: Mapping of symbol -> ranking info for the current date
        
        Returns:
            (composition_records, performance_data)
        """
        if not composition_rows:
            return [], {}

        composition_records: List[Dict] = []

        for row in composition_rows:
            symbol = row['symbol']
            rank = None
            if symbol in current_stocks:
                # From Unit 1 ranking query
                rank = current_stocks[symbol].get('market_cap_rank')
            # Build composition record aligned with schema
            composition_records.append({
                'date': target_date,
                'symbol': symbol,
                'rank_by_market_cap': int(rank) if rank is not None else None,
                'market_cap': row.get('market_cap'),
                'weight': row.get('weight'),
                'price': row.get('close_price'),
                'shares_in_index': row.get('shares_in_index'),
                'notional_value': row.get('notional_value'),
                'created_at': pd.Timestamp.now()
            })

        # Performance fields are repeated per row; take them from the first row
        first = composition_rows[0]
        performance_data = {
            'date': target_date,
            'daily_return': first.get('daily_return'),
            'cumulative_return': first.get('cumulative_return'),
            'stocks_with_returns': first.get('stocks_with_returns', 0)
        }

        return composition_records, performance_data

    def _detect_composition_changes(
        self,
        current_stocks: Dict[str, Dict],
        previous_stocks: Optional[Dict[str, Dict]]
    ) -> List[Dict]:
        """
        Determine entries and exits between previous and current top lists.
        Only ENTER/EXIT are recorded (rank changes of continuing members are ignored).
        
        Returns a list of dicts with keys:
        - symbol: stock symbol
        - rank: for ENTER, the new rank (int); for EXIT, None
        - market_cap: relevant market cap at the time
        """
        changes: List[Dict] = []

        prev = previous_stocks or {}
        current = current_stocks or {}

        prev_symbols = set(prev.keys())
        curr_symbols = set(current.keys())

        # Entries
        entered = curr_symbols - prev_symbols
        for sym in entered:
            info = current[sym]
            changes.append({
                'symbol': sym,
                'rank': info.get('market_cap_rank'),
                'market_cap': info.get('market_cap')
            })

        # Exits
        exited = prev_symbols - curr_symbols
        for sym in exited:
            info = prev[sym]
            changes.append({
                'symbol': sym,
                'rank': None,  # Using None ensures this is classified as EXIT by the storage helper
                'market_cap': info.get('market_cap')
            })

        return changes

    def _store_performance_data(self, performance_data: Dict, target_date: date) -> None:
        """
        Persist a single index_performance record for the given date.
        """
        if not performance_data:
            return

        # Prepare row aligned with index_performance schema
        row = {
            'date': target_date,
            'daily_return': performance_data.get('daily_return'),
            'cumulative_return': performance_data.get('cumulative_return'),
            'created_at': pd.Timestamp.now()
        }
        df = pd.DataFrame([row])
        self.db.bulk_insert_df('index_performance', df, if_exists='append')
        logger.info(
            f"Stored performance record for {target_date}",
            extra={
                'date': target_date.isoformat(),
                'operation': 'performance_storage',
                'daily_return': float(performance_data.get('daily_return')) if performance_data.get('daily_return') is not None else None,
                'cumulative_return': float(performance_data.get('cumulative_return')) if performance_data.get('cumulative_return') is not None else None
            }
        )
    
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
    
    def _has_previous_performance(self, current_date: date) -> bool:
        """Check if there's a previous performance record before the current date."""
        try:
            query = f"""
            SELECT COUNT(*) as count 
            FROM index_performance 
            WHERE date < '{current_date.isoformat()}'
            """
            result = self.db.execute_query(query)
            has_previous = result[0]['count'] > 0
            logger.debug(
                f"Checked for previous performance data before {current_date}: {has_previous}",
                extra={
                    'date': current_date.isoformat(),
                    'operation': 'previous_performance_check',
                    'has_previous_data': has_previous,
                    'previous_records_count': result[0]['count']
                }
            )
            return has_previous
        except Exception as e:
            logger.warning(
                f"Failed to check previous performance data for {current_date}: {str(e)}",
                extra={
                    'date': current_date.isoformat(),
                    'operation': 'previous_performance_check_failed',
                    'error_type': type(e).__name__,
                    'error_details': str(e)
                }
            )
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
            performance_data = result[0] if result else None
            logger.debug(
                f"Retrieved previous performance data for {current_date}: {performance_data is not None}",
                extra={
                    'date': current_date.isoformat(),
                    'operation': 'previous_performance_retrieval',
                    'data_found': performance_data is not None,
                    'cumulative_return': performance_data['cumulative_return'] if performance_data else None
                }
            )
            return performance_data
        except Exception as e:
            logger.warning(
                f"Failed to retrieve previous performance data for {current_date}: {str(e)}",
                extra={
                    'date': current_date.isoformat(),
                    'operation': 'previous_performance_retrieval_failed',
                    'error_type': type(e).__name__,
                    'error_details': str(e)
                }
            )
            return None
    
    def _index_data_exists(self, target_date: date) -> bool:
        """Check if index data already exists for a date."""
        try:
            query = f"SELECT COUNT(*) as count FROM index_performance WHERE date = '{target_date.isoformat()}'"
            result = self.db.execute_query(query)
            data_exists = result[0]['count'] > 0
            if data_exists:
                logger.debug(
                    f"Index data already exists for {target_date}",
                    extra={
                        'date': target_date.isoformat(),
                        'operation': 'index_data_existence_check',
                        'data_exists': True,
                        'records_count': result[0]['count']
                    }
                )
            return data_exists
        except Exception as e:
            logger.warning(
                f"Failed to check index data existence for {target_date}: {str(e)}",
                extra={
                    'date': target_date.isoformat(),
                    'operation': 'index_data_existence_check_failed',
                    'error_type': type(e).__name__,
                    'error_details': str(e)
                }
            )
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
    
    def _invalidate_caches(self, start_date: date, end_date: date) -> None:
        """Invalidate related caches after index construction."""
        try:
            self.cache.delete_pattern(f"*{start_date.isoformat()}*")
            self.cache.delete_pattern(f"*{end_date.isoformat()}*")
            logger.info(f"Invalidated caches for date range {start_date} to {end_date}")
        except Exception as e:
            logger.warning(
                f"Failed to invalidate caches for date range {start_date} to {end_date}: {str(e)}",
                extra={
                    'start_date': start_date.isoformat(),
                    'end_date': end_date.isoformat(),
                    'operation': 'cache_invalidation_failed',
                    'error_type': type(e).__name__,
                    'error_details': str(e)
                }
            )

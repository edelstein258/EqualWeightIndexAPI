"""
Data retrieval service for index performance, composition, and changes.
Handles fetching and caching of index data with optimized queries.
"""
from datetime import date, datetime
from typing import Dict, List, Optional

import pandas as pd
import logging
from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db
from app.core.cache import CacheManager, get_cache, CacheKeys

logger = logging.getLogger(__name__)


class DataRetrievalService:
    """Service for retrieving index data with caching support and shared queries."""

    def __init__(self, db: DatabaseManager = None, cache: CacheManager = None):
        self.settings = get_settings()
        self.db = db or get_db()
        self.cache = cache or get_cache()
    
    # Shared SQL query methods - used by both API and export
    def get_performance_data(self, start_date: date = None, end_date: date = None) -> List[Dict]:
        """Get performance data with optional date filtering."""
        if start_date and end_date:
            query = """
            SELECT date, daily_return, cumulative_return
            FROM index_performance 
            WHERE date BETWEEN ? AND ?
            ORDER BY date
            """
            return self.db.execute_query(query, [start_date.isoformat(), end_date.isoformat()])
        else:
            query = """
            SELECT date, daily_return, cumulative_return
            FROM index_performance
            ORDER BY date
            """
            return self.db.execute_query(query, [])
    
    def get_composition_data(self, target_date: date = None) -> List[Dict]:
        """Get composition data with optional date filtering.
        Uses LEFT JOINs and prefers metadata from daily_stock_data; falls back to stocks if needed.
        This avoids dropping rows when the stocks table is empty.
        """
        if target_date:
            query = """
            SELECT 
                ic.date,
                ic.symbol,
                COALESCE(d.company_name, s.company_name) AS company_name,
                COALESCE(d.sector, s.sector) AS sector,
                COALESCE(d.industry, s.industry) AS industry,
                ic.rank_by_market_cap,
                ic.market_cap,
                ic.weight,
                ic.price,
                ic.shares_in_index,
                ic.notional_value
            FROM index_compositions ic
            LEFT JOIN daily_stock_data d
              ON d.symbol = ic.symbol AND d.date = ic.date
            LEFT JOIN stocks s
              ON s.symbol = ic.symbol AND s.date = ic.date
            WHERE ic.date = ?
            ORDER BY ic.rank_by_market_cap
            """
            return self.db.execute_query(query, [target_date.isoformat()])
        else:
            query = """
            SELECT 
                ic.date,
                ic.symbol,
                COALESCE(d.company_name, s.company_name) AS company_name,
                COALESCE(d.sector, s.sector) AS sector,
                COALESCE(d.industry, s.industry) AS industry,
                ic.rank_by_market_cap,
                ic.market_cap,
                ic.weight,
                ic.price,
                ic.shares_in_index,
                ic.notional_value
            FROM index_compositions ic
            LEFT JOIN daily_stock_data d
              ON d.symbol = ic.symbol AND d.date = ic.date
            LEFT JOIN stocks s
              ON s.symbol = ic.symbol AND s.date = ic.date
            ORDER BY ic.date, ic.rank_by_market_cap
            """
            return self.db.execute_query(query, [])
    
    def get_changes_data(self, start_date: date = None, end_date: date = None) -> List[Dict]:
        """Get composition changes data with optional date filtering.
        LEFT JOIN to daily_stock_data to enrich with metadata even if stocks is empty.
        """
        if start_date and end_date:
            query = """
            SELECT 
                cc.date,
                cc.symbol,
                COALESCE(d.company_name, s.company_name) AS company_name,
                cc.action,
                cc.previous_rank,
                cc.new_rank,
                cc.market_cap,
                cc.replaced_symbol,
                cc.reason
            FROM composition_changes cc
            LEFT JOIN daily_stock_data d
              ON d.symbol = cc.symbol AND d.date = cc.date
            LEFT JOIN stocks s
              ON s.symbol = cc.symbol AND s.date = cc.date
            WHERE cc.date BETWEEN ? AND ?
            ORDER BY cc.date DESC, cc.action, cc.symbol
            """
            return self.db.execute_query(query, [start_date.isoformat(), end_date.isoformat()])
        else:
            query = """
            SELECT 
                cc.date,
                cc.symbol,
                COALESCE(d.company_name, s.company_name) AS company_name,
                cc.action,
                cc.previous_rank,
                cc.new_rank,
                cc.market_cap,
                cc.replaced_symbol,
                cc.reason
            FROM composition_changes cc
            LEFT JOIN daily_stock_data d
              ON d.symbol = cc.symbol AND d.date = cc.date
            LEFT JOIN stocks s
              ON s.symbol = cc.symbol AND s.date = cc.date
            ORDER BY cc.date DESC, cc.action, cc.symbol
            """
            return self.db.execute_query(query, [])

    async def get_index_performance(
        self, 
        start_date: date, 
        end_date: date
    ) -> Dict:
        """
        Get index performance data for a date range with caching.
        Simplified to return only date, daily_return, and cumulative_return.
        
        Args:
            start_date: Start date for performance data
            end_date: End date for performance data
            
        Returns:
            Dictionary with simplified performance data
        """
        logger.info(f"Getting index performance start_date={start_date} end_date={end_date}")
        
        # Check cache first
        cache_key = CacheKeys.index_performance(start_date.isoformat(), end_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Performance data retrieved from cache")
            return cached_data
        
        try:
            # Use shared query method
            result = self.get_performance_data(start_date, end_date)
            
            response_data = {
                "success": True,
                "performance": result,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_records": len(result)
            }
            
            # Cache the result
            self.cache.set(cache_key, response_data, ttl=self.settings.cache_ttl)
            
            logger.info(f"Performance data retrieved from database records={len(result)}")
            return response_data
            
        except Exception as e:
            logger.error(f"Failed to get performance data: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "performance": [],
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_records": 0
            }

    async def get_index_composition(self, target_date: date) -> Dict:
        """
        Get index composition for a specific date with caching.
        Straightforward request - returns daily composition for single day only.
        
        Args:
            target_date: Date to get composition for
            
        Returns:
            Dictionary with composition data (no analytics)
        """
        logger.info(f"Getting index composition date={target_date}")
        
        # Check cache first
        cache_key = CacheKeys.index_composition(target_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Composition data retrieved from cache")
            return cached_data
        
        try:
            # Use shared query method
            result = self.get_composition_data(target_date)
            
            # Simple response with no analytics - just the composition data
            response_data = {
                "success": True,
                "composition": result,
                "date": target_date.isoformat(),
                "total_stocks": len(result)
            }
            
            # Cache the result
            self.cache.set(cache_key, response_data, ttl=self.settings.cache_ttl)
            
            logger.info(f"Composition data retrieved date={target_date} stocks={len(result)}")
            return response_data
            
        except Exception as e:
            logger.error(f"Failed to get composition data for date={target_date}: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "composition": [],
                "date": target_date.isoformat(),
                "total_stocks": 0
            }

    async def get_composition_changes(
        self, 
        start_date: date, 
        end_date: date
    ) -> Dict:
        """
        Get composition changes for a date range with caching.
        
        Args:
            start_date: Start date for changes
            end_date: End date for changes
            
        Returns:
            Dictionary with composition changes data
        """
        logger.info(f"Getting composition changes start_date={start_date} end_date={end_date}")
        
        # Check cache first
        cache_key = CacheKeys.composition_changes(start_date.isoformat(), end_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Composition changes retrieved from cache")
            return cached_data
        
        try:
            # Use shared query method
            result = self.get_changes_data(start_date, end_date)
            
            # Calculate change analytics
            analytics = self._calculate_changes_analytics(result)
            
            # Group changes by date for summary
            summary = self._create_changes_summary(result)
            
            response_data = {
                "success": True,
                "changes": result,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_changes": len(result),
                "analytics": analytics,
                "summary": summary
            }
            
            # Cache the result
            self.cache.set(cache_key, response_data, ttl=self.settings.cache_ttl)
            
            logger.info(f"Composition changes retrieved changes={len(result)}")
            return response_data
            
        except Exception as e:
            logger.error(f"Failed to get composition changes: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "changes": [],
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_changes": 0
            }

    def _calculate_changes_analytics(self, changes_data: List[Dict]) -> Dict:
        """Calculate analytics for composition changes."""
        if not changes_data:
            return {}
        
        try:
            df = pd.DataFrame(changes_data)
            
            # Count by action
            action_counts = df['action'].value_counts().to_dict()
            
            # Changes by date
            date_counts = df['date'].value_counts().sort_index().to_dict()
            
            # Most active stocks (stocks that changed most frequently)
            stock_activity = df['symbol'].value_counts().head(10).to_dict()
            
            analytics = {
                "total_enters": action_counts.get('ENTER', 0),
                "total_exits": action_counts.get('EXIT', 0),
                "changes_by_date": date_counts,
                "most_active_stocks": stock_activity,
                "avg_changes_per_day": len(changes_data) / len(date_counts) if date_counts else 0,
                "unique_dates_with_changes": len(date_counts),
                "unique_stocks_affected": df['symbol'].nunique()
            }
            
            return analytics
            
        except Exception as e:
            logger.error(f"Failed to calculate changes analytics: {e}", exc_info=True)
            return {}

    def _create_changes_summary(self, changes_data: List[Dict]) -> Dict:
        """Create a summary of composition changes by date."""
        if not changes_data:
            return {}
        
        try:
            df = pd.DataFrame(changes_data)
            
            summary_by_date = {}
            
            for date_str in df['date'].unique():
                date_changes = df[df['date'] == date_str]
                enters = date_changes[date_changes['action'] == 'ENTER']
                exits = date_changes[date_changes['action'] == 'EXIT']
                
                summary_by_date[date_str] = {
                    "total_changes": len(date_changes),
                    "stocks_entered": len(enters),
                    "stocks_exited": len(exits),
                    "entered_stocks": enters['symbol'].tolist(),
                    "exited_stocks": exits['symbol'].tolist()
                }
            
            return summary_by_date
            
        except Exception as e:
            logger.error(f"Failed to create changes summary: {e}", exc_info=True)
            return {}

    async def get_latest_performance(self) -> Optional[Dict]:
        """Get the most recent performance record."""
        try:
            query = """
            SELECT * FROM index_performance 
            ORDER BY date DESC 
            LIMIT 1
            """
            result = self.db.execute_query(query)
            return result[0] if result else None
            
        except Exception as e:
            logger.error(f"Failed to get latest performance: {e}", exc_info=True)
            return None

    async def get_performance_summary(self) -> Dict:
        """Get a summary of index performance metrics."""
        try:
            query = """
            SELECT 
                COUNT(*) as total_days,
                MIN(date) as inception_date,
                MAX(date) as latest_date,
                AVG(daily_return) as avg_daily_return,
                STDDEV(daily_return) as volatility
            FROM index_performance 
            WHERE daily_return IS NOT NULL
            """
            
            result = self.db.execute_query(query)
            
            if result:
                summary = result[0]
                # Calculate additional metrics
                if summary['inception_date'] and summary['latest_date']:
                    latest_performance = await self.get_latest_performance()
                    if latest_performance:
                        summary['cumulative_return'] = latest_performance['cumulative_return']
                
                return {"success": True, "summary": summary}
            
            return {"success": False, "error": "No performance data found"}
            
        except Exception as e:
            logger.error(f"Failed to get performance summary: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

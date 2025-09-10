"""
Data retrieval service for index performance, composition, and changes.
Handles fetching and caching of index data with optimized queries.
"""
from datetime import date, datetime
from typing import Dict, List, Optional

import pandas as pd
import structlog
from app.core.config import get_settings
from app.core.database import DatabaseManager, get_db
from app.core.cache import CacheManager, get_cache, CacheKeys

logger = structlog.get_logger(__name__)


class DataRetrievalService:
    """Service for retrieving index data with caching support."""
    
    def __init__(self, db: DatabaseManager = None, cache: CacheManager = None):
        self.settings = get_settings()
        self.db = db or get_db()
        self.cache = cache or get_cache()
    
    async def get_index_performance(
        self, 
        start_date: date, 
        end_date: date
    ) -> Dict:
        """
        Get index performance data for a date range with caching.
        
        Args:
            start_date: Start date for performance data
            end_date: End date for performance data
            
        Returns:
            Dictionary with performance data and metadata
        """
        logger.info("Getting index performance", start_date=start_date, end_date=end_date)
        
        # Check cache first
        cache_key = CacheKeys.index_performance(start_date.isoformat(), end_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Performance data retrieved from cache")
            return cached_data
        
        try:
            # Query performance data
            query = """
            SELECT 
                date,
                index_value,
                daily_return,
                cumulative_return,
                total_market_cap,
                total_notional_value,
                number_of_stocks,
                volatility
            FROM index_performance 
            WHERE date BETWEEN ? AND ?
            ORDER BY date
            """
            
            result = self.db.execute_query(
                query, 
                [start_date.isoformat(), end_date.isoformat()]
            )
            
            # Calculate additional analytics
            analytics = self._calculate_performance_analytics(result)
            
            response_data = {
                "success": True,
                "performance": result,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_records": len(result),
                "analytics": analytics
            }
            
            # Cache the result
            self.cache.set(cache_key, response_data, ttl=self.settings.cache_ttl)
            
            logger.info("Performance data retrieved from database", records=len(result))
            return response_data
            
        except Exception as e:
            logger.error("Failed to get performance data", error=str(e))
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
        
        Args:
            target_date: Date to get composition for
            
        Returns:
            Dictionary with composition data
        """
        logger.info("Getting index composition", date=target_date)
        
        # Check cache first
        cache_key = CacheKeys.index_composition(target_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Composition data retrieved from cache")
            return cached_data
        
        try:
            # Query composition with stock metadata
            query = """
            SELECT 
                ic.date,
                ic.symbol,
                s.company_name,
                s.sector,
                s.industry,
                ic.rank_by_market_cap,
                ic.market_cap,
                ic.weight,
                ic.price,
                ic.shares_in_index,
                ic.notional_value
            FROM index_compositions ic
            JOIN stocks s ON ic.symbol = s.symbol
            WHERE ic.date = ?
            ORDER BY ic.rank_by_market_cap
            """
            
            result = self.db.execute_query(query, [target_date.isoformat()])
            
            # Calculate composition analytics
            analytics = self._calculate_composition_analytics(result) if result else {}
            
            response_data = {
                "success": True,
                "composition": result,
                "date": target_date.isoformat(),
                "total_stocks": len(result),
                "analytics": analytics
            }
            
            # Cache the result
            self.cache.set(cache_key, response_data, ttl=self.settings.cache_ttl)
            
            logger.info("Composition data retrieved", date=target_date, stocks=len(result))
            return response_data
            
        except Exception as e:
            logger.error("Failed to get composition data", date=target_date, error=str(e))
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
        logger.info("Getting composition changes", start_date=start_date, end_date=end_date)
        
        # Check cache first
        cache_key = CacheKeys.composition_changes(start_date.isoformat(), end_date.isoformat())
        cached_data = self.cache.get(cache_key)
        
        if cached_data is not None:
            logger.info("Composition changes retrieved from cache")
            return cached_data
        
        try:
            # Query composition changes with stock metadata
            query = """
            SELECT 
                cc.date,
                cc.symbol,
                s.company_name,
                cc.action,
                cc.previous_rank,
                cc.new_rank,
                cc.market_cap,
                cc.replaced_symbol,
                cc.reason
            FROM composition_changes cc
            LEFT JOIN stocks s ON cc.symbol = s.symbol
            WHERE cc.date BETWEEN ? AND ?
            ORDER BY cc.date DESC, cc.action, cc.symbol
            """
            
            result = self.db.execute_query(
                query, 
                [start_date.isoformat(), end_date.isoformat()]
            )
            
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
            
            logger.info("Composition changes retrieved", changes=len(result))
            return response_data
            
        except Exception as e:
            logger.error("Failed to get composition changes", error=str(e))
            return {
                "success": False,
                "error": str(e),
                "changes": [],
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_changes": 0
            }
    
    def _calculate_performance_analytics(self, performance_data: List[Dict]) -> Dict:
        """Calculate additional performance analytics."""
        if not performance_data:
            return {}
        
        try:
            df = pd.DataFrame(performance_data)
            
            # Convert numeric columns
            df['daily_return'] = pd.to_numeric(df['daily_return'], errors='coerce')
            df['index_value'] = pd.to_numeric(df['index_value'], errors='coerce')
            
            # Filter out null returns
            returns = df['daily_return'].dropna()
            
            if len(returns) == 0:
                return {}
            
            analytics = {
                "total_return_pct": float(df['cumulative_return'].iloc[-1]) if not df['cumulative_return'].iloc[-1] is None else 0.0,
                "avg_daily_return": float(returns.mean()),
                "volatility": float(returns.std()) if len(returns) > 1 else 0.0,
                "best_day": float(returns.max()),
                "worst_day": float(returns.min()),
                "positive_days": int((returns > 0).sum()),
                "negative_days": int((returns < 0).sum()),
                "total_trading_days": len(returns),
                "sharpe_ratio": float(returns.mean() / returns.std()) if returns.std() > 0 else 0.0,
                "max_index_value": float(df['index_value'].max()),
                "min_index_value": float(df['index_value'].min()),
                "final_index_value": float(df['index_value'].iloc[-1]),
                "initial_index_value": float(df['index_value'].iloc[0])
            }
            
            return analytics
            
        except Exception as e:
            logger.error("Failed to calculate performance analytics", error=str(e))
            return {}
    
    def _calculate_composition_analytics(self, composition_data: List[Dict]) -> Dict:
        """Calculate composition analytics like sector allocation."""
        if not composition_data:
            return {}
        
        try:
            df = pd.DataFrame(composition_data)
            
            # Sector allocation
            sector_allocation = df.groupby('sector').agg({
                'weight': 'sum',
                'symbol': 'count',
                'market_cap': ['mean', 'sum']
            }).round(4)
            
            sector_allocation.columns = ['total_weight', 'stock_count', 'avg_market_cap', 'total_market_cap']
            sector_allocation = sector_allocation.reset_index()
            
            # Top holdings
            top_holdings = df.nlargest(10, 'market_cap')[['symbol', 'company_name', 'market_cap', 'weight']].to_dict('records')
            
            analytics = {
                "sector_allocation": sector_allocation.to_dict('records'),
                "top_holdings": top_holdings,
                "total_market_cap": float(df['market_cap'].sum()),
                "avg_market_cap": float(df['market_cap'].mean()),
                "median_market_cap": float(df['market_cap'].median()),
                "largest_holding_pct": float(df['market_cap'].max() / df['market_cap'].sum() * 100),
                "smallest_holding_pct": float(df['market_cap'].min() / df['market_cap'].sum() * 100)
            }
            
            return analytics
            
        except Exception as e:
            logger.error("Failed to calculate composition analytics", error=str(e))
            return {}
    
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
            logger.error("Failed to calculate changes analytics", error=str(e))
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
            logger.error("Failed to create changes summary", error=str(e))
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
            logger.error("Failed to get latest performance", error=str(e))
            return None
    
    async def get_performance_summary(self) -> Dict:
        """Get a summary of index performance metrics."""
        try:
            query = """
            SELECT 
                COUNT(*) as total_days,
                MIN(date) as inception_date,
                MAX(date) as latest_date,
                MIN(index_value) as min_index_value,
                MAX(index_value) as max_index_value,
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
                        summary['current_index_value'] = latest_performance['index_value']
                        summary['cumulative_return'] = latest_performance['cumulative_return']
                
                return {"success": True, "summary": summary}
            
            return {"success": False, "error": "No performance data found"}
            
        except Exception as e:
            logger.error("Failed to get performance summary", error=str(e))
            return {"success": False, "error": str(e)}

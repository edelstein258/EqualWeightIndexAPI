"""
Database connection and management using DuckDB.
Handles connection lifecycle, schema initialization, and query execution.
"""
import asyncio
import os
import logging
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import duckdb
import pandas as pd
from app.core.config import get_settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages DuckDB connections and operations."""
    
    def __init__(self):
        self.settings = get_settings()
        # Single connection pattern - DuckDB is embedded and thread-safe for reads
        # Multiple connections would create file locking issues
        self._connection: Optional[duckdb.DuckDBPyConnection] = None
        # Track schema initialization to avoid repeated setup
        self._initialized = False
    
    def get_connection(self) -> duckdb.DuckDBPyConnection:
        """Get or create a DuckDB connection."""
        if self._connection is None:
            db_path = self.settings.database_path
            logger.info(f"Connecting to DuckDB at: {db_path}")
            # check if path file exists
            if os.path.exists(db_path):
                logger.info("Database file exists, size: %d bytes", os.path.getsize(db_path))
            else:
                logger.info("Database file does not exist, will be created.")

            # Create data directory if it doesn't exist - prevents startup failures
            db_path.parent.mkdir(parents=True, exist_ok=True)
            # DuckDB creates the file if it doesn't exist
            self._connection = duckdb.connect(str(db_path))
            
            # Apply performance optimizations on first connection
            self._configure_connection()
        
        return self._connection
    
    def _configure_connection(self):
        """Configure DuckDB connection for optimal performance."""
        if self._connection:
            # 2GB memory limit balances performance with system stability
            # DuckDB can use more but this prevents OOM issues
            self._connection.execute("SET memory_limit = '2GB'")
            
            # Use 4 threads for parallel query processing - good balance for most systems
            # More threads don't always help due to coordination overhead
            self._connection.execute("SET threads = 4")
            
            # ASC order default optimizes for time-series queries (most common pattern)
            self._connection.execute("SET default_order = 'ASC'")
            
            logger.info("DuckDB connection configured for optimal performance")
    
    def initialize_schema(self):
        """Initialize the database schema if not already done."""
        # Idempotent operation - safe to call multiple times
        if self._initialized:
            return
        
        schema_path = Path("data/schema.sql")
        if not schema_path.exists():
            logger.error(f"Schema file not found: {schema_path}")
            raise FileNotFoundError(f"Schema file not found: {schema_path}")
        
        conn = self.get_connection()
        
        try:
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema_sql = f.read()
            
            # Split on semicolons to handle multiple DDL statements
            # SQL files often contain CREATE TABLE, CREATE INDEX, etc. in sequence
            statements = [stmt.strip() for stmt in schema_sql.split(';') if stmt.strip()]
            
            for statement in statements:
                if statement:
                    try:
                        conn.execute(statement)
                        logger.debug(f"Executed schema statement: {statement[:50]}...")
                    except Exception as e:
                        # Expected for CREATE IF NOT EXISTS statements on restart
                        logger.warning(f"Schema statement failed (may be expected): {e}")
            
            self._initialized = True
            logger.info("Database schema initialized successfully")
            
        except Exception as e:
            logger.error(f"Failed to initialize schema: {e}")
            raise
    
    @contextmanager
    def get_cursor(self):
        """Get a database cursor context manager."""
        # Context manager ensures proper cursor cleanup even on exceptions
        # Prevents cursor leaks that could cause connection issues
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            yield cursor
        finally:
            cursor.close()
    
    def execute_query(self, query: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Execute a query and return results as list of dictionaries."""
        conn = self.get_connection()
        try:
            # Parameterized queries prevent SQL injection attacks
            if params:
                result = conn.execute(query, params).fetchall()
            else:
                result = conn.execute(query).fetchall()
            
            # Extract column names from cursor description for dictionary keys
            columns = [desc[0] for desc in conn.description] if conn.description else []
            
            # Convert to dictionaries for easier JSON serialization in API responses
            return [dict(zip(columns, row)) for row in result]
            
        except Exception as e:
            logger.error(f"Query execution failed: {e}")
            logger.error(f"Query: {query}")
            if params:
                logger.error(f"Params: {params}")
            raise
    
    def execute_query_df(self, query: str, params: Optional[Dict[str, Any]] = None) -> pd.DataFrame:
        """Execute a query and return results as pandas DataFrame."""
        conn = self.get_connection()
        try:
            # Direct DataFrame conversion leverages DuckDB's zero-copy integration with pandas
            # Much faster than converting through dictionaries for analytical operations
            if params:
                return conn.execute(query, params).df()
            else:
                return conn.execute(query).df()
                
        except Exception as e:
            logger.error(f"Query execution failed: {e}")
            logger.error(f"Query: {query}")
            if params:
                logger.error(f"Params: {params}")
            raise
    
    def execute_insert(self, query: str, data: Union[List[tuple], pd.DataFrame]) -> int:
        """Execute an insert statement with data."""
        conn = self.get_connection()
        try:
            if isinstance(data, pd.DataFrame):
                # DuckDB can directly query pandas DataFrames for massive performance gains
                # Avoids row-by-row insertion which is orders of magnitude slower
                conn.register('temp_data', data)
                # Parse table name from INSERT query - brittle but works for our use case
                table_name = query.split('INTO')[1].split('(')[0].strip()
                result = conn.execute(f"INSERT INTO {table_name} SELECT * FROM temp_data")
                conn.unregister('temp_data')
            else:
                # Fallback to traditional executemany for tuple data
                result = conn.executemany(query, data)
            
            return result.rowcount if hasattr(result, 'rowcount') else len(data)
            
        except Exception as e:
            logger.error(f"Insert execution failed: {e}")
            logger.error(f"Query: {query}")
            raise
    
    def bulk_insert_df(self, table_name: str, df: pd.DataFrame, if_exists: str = 'append', on_conflict: Optional[str] = None, conflict_target: Optional[List[str]] = None) -> int:
        """Bulk insert DataFrame into table using DuckDB's efficient methods.

        Args:
            table_name: Destination table
            df: DataFrame to insert
            if_exists: 'append' (default), 'replace', or 'fail'
            on_conflict: None (default) or 'do_nothing' or 'do_update'
            conflict_target: Columns that define the conflict target (e.g., ['symbol','date'])
        """
        conn = self.get_connection()
        try:
            if df is None or df.empty:
                return 0
            # Register DataFrame as temporary view - DuckDB's zero-copy integration
            # Allows SQL queries directly on pandas data without serialization
            conn.register('bulk_data', df)
            
            # Handle different insertion modes
            if if_exists == 'replace':
                # Truncate table first - faster than DROP/CREATE
                conn.execute(f"DELETE FROM {table_name}")
            elif if_exists == 'fail':
                # Fail-safe mode prevents accidental data overwrites
                count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
                if count > 0:
                    raise ValueError(f"Table {table_name} already contains data")
            
            # Build insert SQL with DuckDB-compatible upsert handling
            if on_conflict and conflict_target:
                # DuckDB approach: Delete existing records first, then insert
                if on_conflict in ['do_update', 'do_nothing']:
                    # First, delete existing records that would conflict
                    if len(conflict_target) == 1:
                        key_col = conflict_target[0]
                        delete_sql = f"DELETE FROM {table_name} WHERE {key_col} IN (SELECT {key_col} FROM bulk_data)"
                    elif len(conflict_target) == 2:
                        key1, key2 = conflict_target
                        delete_sql = f"DELETE FROM {table_name} WHERE ({key1}, {key2}) IN (SELECT {key1}, {key2} FROM bulk_data)"
                    else:
                        # Fallback for complex keys
                        where_conditions = ' AND '.join([f"{table_name}.{col} = bulk_data.{col}" for col in conflict_target])
                        delete_sql = f"DELETE FROM {table_name} WHERE EXISTS (SELECT 1 FROM bulk_data WHERE {where_conditions})"
                    
                    # Execute delete only if we're doing updates
                    if on_conflict == 'do_update':
                        conn.execute(delete_sql)
                        logger.debug(f"Deleted existing records for upsert in {table_name}")
                    elif on_conflict == 'do_nothing':
                        # For do_nothing, we filter out existing records instead of deleting
                        if len(conflict_target) == 2:
                            key1, key2 = conflict_target
                            sql = f"""
                                INSERT INTO {table_name} 
                                SELECT * FROM bulk_data 
                                WHERE (bulk_data.{key1}, bulk_data.{key2}) NOT IN 
                                (SELECT {key1}, {key2} FROM {table_name})
                            """
                        else:
                            # Single key version
                            key_col = conflict_target[0]
                            sql = f"""
                                INSERT INTO {table_name} 
                                SELECT * FROM bulk_data 
                                WHERE bulk_data.{key_col} NOT IN (SELECT {key_col} FROM {table_name})
                            """
                        result = conn.execute(sql)
                        conn.unregister('bulk_data')
                        return result.rowcount if hasattr(result, 'rowcount') else 0
                
                # Now insert all records (for do_update) or fall through for regular insert
                sql = f"INSERT INTO {table_name} SELECT * FROM bulk_data"
            else:
                # Default bulk insert via SELECT - much faster than row-by-row insertion
                sql = f"INSERT INTO {table_name} SELECT * FROM bulk_data"

            result = conn.execute(sql)
            conn.unregister('bulk_data')
            
            # Handle rowcount reporting for different scenarios
            if hasattr(result, 'rowcount') and result.rowcount >= 0:
                rows_inserted = result.rowcount
            else:
                # DuckDB may return -1 for some operations, use DataFrame length as fallback
                rows_inserted = len(df)
            
            logger.info(f"Bulk processed {rows_inserted} rows for {table_name}")
            return rows_inserted
            
        except Exception as e:
            logger.error(f"Bulk insert failed: {e}")
            raise
    
    def get_table_info(self, table_name: str) -> Dict[str, Any]:
        """Get information about a table."""
        query = f"DESCRIBE {table_name}"
        try:
            result = self.execute_query(query)
            return {
                'columns': result,
                'row_count': self.execute_query(f"SELECT COUNT(*) as count FROM {table_name}")[0]['count']
            }
        except Exception as e:
            logger.error(f"Failed to get table info for {table_name}: {e}")
            return {'columns': [], 'row_count': 0}
    
    def table_exists(self, table_name: str) -> bool:
        """Check if a table exists."""
        # Use INFORMATION_SCHEMA for standard SQL compatibility
        # More reliable than SHOW TABLES which varies between databases
        query = """
        SELECT COUNT(*) as count 
        FROM information_schema.tables 
        WHERE table_name = ?
        """
        try:
            result = self.execute_query(query, {'table_name': table_name})
            return result[0]['count'] > 0
        except:
            # Broad exception handling - any error means table doesn't exist or isn't accessible
            return False
    
    def close(self):
        """Close the database connection."""
        if self._connection:
            self._connection.close()
            self._connection = None
            logger.info("Database connection closed")


# Global database manager instance - singleton pattern for connection management
# DuckDB's file-based nature requires careful connection management to avoid locks
db_manager = DatabaseManager()


def get_db() -> DatabaseManager:
    """Dependency to get database manager instance."""
    # Lazy schema initialization ensures database is ready before use
    # Critical for FastAPI dependency injection pattern
    if not db_manager._initialized:
        db_manager.initialize_schema()
    return db_manager


@asynccontextmanager
async def get_db_async():
    """Async context manager for database operations."""
    db = get_db()
    try:
        yield db
    finally:
        # DuckDB connections are lightweight and thread-safe
        # No need to close/cleanup like traditional connection pools
        pass


# Utility functions for common database operations
def init_database():
    """Initialize the database and schema."""
    db = get_db()
    db.initialize_schema()
    logger.info("Database initialization completed")


async def check_database_health() -> Dict[str, Any]:
    """Check database health and connectivity."""
    try:
        db = get_db()
        # Simple query to verify connection and basic functionality
        result = db.execute_query("SELECT 1 as test")
        
        # Check all core tables used by the application
        # Provides insight into data availability for troubleshooting
        tables = ['stocks', 'daily_stock_data', 'index_compositions', 'index_performance', 'composition_changes']
        table_info = {}
        
        for table in tables:
            try:
                info = db.get_table_info(table)
                table_info[table] = info['row_count']
            except Exception as e:
                # Individual table failures shouldn't crash health check
                table_info[table] = f"Error: {str(e)}"
        
        return {
            'status': 'healthy',
            'connection': 'ok',
            'test_query': result[0]['test'] == 1,
            'tables': table_info
        }
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return {
            'status': 'unhealthy',
            'error': str(e),
            'connection': 'failed'
        }

"""
Database connection and management using DuckDB.
Handles connection lifecycle, schema initialization, and query execution.
"""
import asyncio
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
        self._connection: Optional[duckdb.DuckDBPyConnection] = None
        self._initialized = False
    
    def get_connection(self) -> duckdb.DuckDBPyConnection:
        """Get or create a DuckDB connection."""
        if self._connection is None:
            db_path = self.settings.database_path
            # Ensure the data directory exists
            db_path.parent.mkdir(parents=True, exist_ok=True)
            
            logger.info(f"Connecting to DuckDB at: {db_path}")
            self._connection = duckdb.connect(str(db_path))
            
            # Configure DuckDB for better performance
            self._configure_connection()
        
        return self._connection
    
    def _configure_connection(self):
        """Configure DuckDB connection for optimal performance."""
        if self._connection:
            # Set memory limit (adjust based on available RAM)
            self._connection.execute("SET memory_limit = '2GB'")
            
            # Enable parallel processing
            self._connection.execute("SET threads = 4")
            
            # Optimize for analytical workloads
            self._connection.execute("SET default_order = 'ASC'")
            
            logger.info("DuckDB connection configured for optimal performance")
    
    def initialize_schema(self):
        """Initialize the database schema if not already done."""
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
            
            # Execute schema in parts to handle multiple statements
            statements = [stmt.strip() for stmt in schema_sql.split(';') if stmt.strip()]
            
            for statement in statements:
                if statement:
                    try:
                        conn.execute(statement)
                        logger.debug(f"Executed schema statement: {statement[:50]}...")
                    except Exception as e:
                        logger.warning(f"Schema statement failed (may be expected): {e}")
            
            self._initialized = True
            logger.info("Database schema initialized successfully")
            
        except Exception as e:
            logger.error(f"Failed to initialize schema: {e}")
            raise
    
    @contextmanager
    def get_cursor(self):
        """Get a database cursor context manager."""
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
            if params:
                result = conn.execute(query, params).fetchall()
            else:
                result = conn.execute(query).fetchall()
            
            # Get column names
            columns = [desc[0] for desc in conn.description] if conn.description else []
            
            # Convert to list of dictionaries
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
                # Use DuckDB's efficient DataFrame insertion
                conn.register('temp_data', data)
                # Extract table name from INSERT statement
                table_name = query.split('INTO')[1].split('(')[0].strip()
                result = conn.execute(f"INSERT INTO {table_name} SELECT * FROM temp_data")
                conn.unregister('temp_data')
            else:
                result = conn.executemany(query, data)
            
            return result.rowcount if hasattr(result, 'rowcount') else len(data)
            
        except Exception as e:
            logger.error(f"Insert execution failed: {e}")
            logger.error(f"Query: {query}")
            raise
    
    def bulk_insert_df(self, table_name: str, df: pd.DataFrame, if_exists: str = 'append') -> int:
        """Bulk insert DataFrame into table using DuckDB's efficient methods."""
        conn = self.get_connection()
        try:
            # Register DataFrame as temporary view
            conn.register('bulk_data', df)
            
            if if_exists == 'replace':
                conn.execute(f"DELETE FROM {table_name}")
            elif if_exists == 'fail':
                # Check if table has data
                count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
                if count > 0:
                    raise ValueError(f"Table {table_name} already contains data")
            
            # Insert data
            result = conn.execute(f"INSERT INTO {table_name} SELECT * FROM bulk_data")
            conn.unregister('bulk_data')
            
            rows_inserted = result.rowcount if hasattr(result, 'rowcount') else len(df)
            logger.info(f"Bulk inserted {rows_inserted} rows into {table_name}")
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
        query = """
        SELECT COUNT(*) as count 
        FROM information_schema.tables 
        WHERE table_name = ?
        """
        try:
            result = self.execute_query(query, {'table_name': table_name})
            return result[0]['count'] > 0
        except:
            return False
    
    def close(self):
        """Close the database connection."""
        if self._connection:
            self._connection.close()
            self._connection = None
            logger.info("Database connection closed")


# Global database manager instance
db_manager = DatabaseManager()


def get_db() -> DatabaseManager:
    """Dependency to get database manager instance."""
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
        # DuckDB connections are lightweight, so we don't need to close them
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
        # Test basic query
        result = db.execute_query("SELECT 1 as test")
        
        # Get table counts
        tables = ['stocks', 'daily_stock_data', 'index_compositions', 'index_performance', 'composition_changes']
        table_info = {}
        
        for table in tables:
            try:
                info = db.get_table_info(table)
                table_info[table] = info['row_count']
            except Exception as e:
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

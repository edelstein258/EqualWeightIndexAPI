"""
Application configuration using Pydantic settings.
Handles environment variables and configuration management.
"""
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings with environment variable support."""
    
    # Pydantic settings automatically load from environment variables and .env files
    # This eliminates manual os.getenv() calls and provides type validation
    model_config = SettingsConfigDict(
        env_file=".env",  # Load from .env file for development convenience
        env_file_encoding="utf-8",  # Handle international characters in config
        case_sensitive=False  # Allow ENV_VAR or env_var formats
    )
    
    # API Configuration - metadata for FastAPI documentation and server setup
    api_title: str = "Equal Weight Index API"
    api_description: str = "REST API for managing equal-weighted stock index"
    api_version: str = "1.0.0"
    # Use aliases to map to standard environment variable names
    api_host: str = Field(default="*******", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    # Reload disabled by default in production for security/performance
    api_reload: bool = Field(default=False, alias="API_RELOAD")
    
    # Database Configuration - DuckDB chosen for analytical workloads and columnar storage
    # Perfect for time-series financial data with complex aggregations
    database_url: str = Field(
        default="duckdb:///app/data/stock_index.duckdb",
        alias="DATABASE_URL"
    )
    
    # Redis Configuration - separate connection parameters for flexibility
    # Supports both URL format and individual parameters for different deployment scenarios
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    redis_host: str = Field(default="localhost", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_db: int = Field(default=0, alias="REDIS_DB")  # Use DB 0 to avoid conflicts
    redis_password: Optional[str] = Field(default=None, alias="REDIS_PASSWORD")
    
    # Cache Configuration - balanced between freshness and performance
    cache_ttl: int = Field(default=3600, alias="CACHE_TTL")  # 1 hour balances data freshness vs performance
    cache_prefix: str = "equal_weight_index"  # Namespace to avoid collisions with other apps
    
    # Data Source API Keys (optional) - multiple sources for redundancy and rate limit management
    # Currently using yfinance as primary source, these are for future expansion
    alpha_vantage_api_key: Optional[str] = Field(default=None, alias="ALPHA_VANTAGE_API_KEY")
    iex_cloud_api_key: Optional[str] = Field(default=None, alias="IEX_CLOUD_API_KEY")
    polygon_api_key: Optional[str] = Field(default=None, alias="POLYGON_API_KEY")
    
    # Application Settings - reliability and observability configuration
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")  # INFO level balances verbosity vs noise
    max_retries: int = Field(default=3, alias="MAX_RETRIES")  # 3 retries handles transient network issues
    request_timeout: int = Field(default=30, alias="REQUEST_TIMEOUT")  # 30s timeout for external API calls
    
    # Data Settings - define scope of financial data processing
    historical_days: int = Field(default=30, alias="HISTORICAL_DAYS")  # 30 days balances data coverage vs processing time
    top_stocks_count: int = Field(default=100, alias="TOP_STOCKS_COUNT")  # Top 100 stocks by market cap for equal weighting
    
    # Index Settings - core parameters for index calculation methodology
    initial_index_value: float = Field(default=1000.0, alias="INITIAL_INDEX_VALUE")  # Standard base of 1000 for easy percentage calculations
    rebalance_frequency: str = Field(default="daily", alias="REBALANCE_FREQUENCY")  # Daily rebalancing for equal weighting accuracy
    
    # Export Settings - data export limits to prevent resource exhaustion
    export_directory: str = Field(default="./exports", alias="EXPORT_DIRECTORY")
    max_export_rows: int = Field(default=100000, alias="MAX_EXPORT_ROWS")  # 100K row limit prevents memory issues
    
    # Rate Limiting - protect against API abuse while allowing reasonable usage
    rate_limit_calls: int = Field(default=100, alias="RATE_LIMIT_CALLS")  # 100 calls per hour is reasonable for most use cases
    rate_limit_period: int = Field(default=3600, alias="RATE_LIMIT_PERIOD")  # 1 hour window
    
    @property
    def database_path(self) -> Path:
        """Get the database file path."""
        # Extract file path from DuckDB URL format for file operations
        # Fallback ensures we always have a valid path even with malformed URLs
        if self.database_url.startswith("duckdb:///"):
            path_str = self.database_url.replace("duckdb:///", "")
            return Path(path_str)
        else:
            return Path("./data/stock_index.duckdb")
    
    @property
    def redis_connection_kwargs(self) -> dict:
        """Get Redis connection kwargs."""
        # Build Redis connection parameters from individual settings
        # decode_responses=True ensures we get strings instead of bytes from Redis
        kwargs = {
            "host": self.redis_host,
            "port": self.redis_port,
            "db": self.redis_db,
            "decode_responses": True  # Automatic bytes->string conversion
        }
        # Only include password if provided to avoid authentication errors
        if self.redis_password:
            kwargs["password"] = self.redis_password
        return kwargs
    
    def get_cache_key(self, prefix: str, *args) -> str:
        """Generate a cache key with the application prefix."""
        # Hierarchical key naming with app prefix prevents cache collisions
        # Colon separator is Redis convention for namespace hierarchy
        key_parts = [self.cache_prefix, prefix] + [str(arg) for arg in args]
        return ":".join(key_parts)


@lru_cache()
def get_settings() -> Settings:
    """Get cached application settings."""
    # LRU cache ensures settings are loaded only once per process
    # Critical for performance since settings are accessed frequently
    return Settings()

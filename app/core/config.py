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
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False
    )
    
    # API Configuration
    api_title: str = "Equal Weight Index API"
    api_description: str = "REST API for managing equal-weighted stock index"
    api_version: str = "1.0.0"
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    api_reload: bool = Field(default=False, alias="API_RELOAD")
    
    # Database Configuration
    database_url: str = Field(
        default="duckdb:///app/data/stock_index.duckdb",
        alias="DATABASE_URL"
    )
    
    # Redis Configuration
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    redis_host: str = Field(default="localhost", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_db: int = Field(default=0, alias="REDIS_DB")
    redis_password: Optional[str] = Field(default=None, alias="REDIS_PASSWORD")
    
    # Cache Configuration
    cache_ttl: int = Field(default=3600, alias="CACHE_TTL")  # 1 hour default
    cache_prefix: str = "equal_weight_index"
    
    # Data Source API Keys (optional)
    alpha_vantage_api_key: Optional[str] = Field(default=None, alias="ALPHA_VANTAGE_API_KEY")
    iex_cloud_api_key: Optional[str] = Field(default=None, alias="IEX_CLOUD_API_KEY")
    polygon_api_key: Optional[str] = Field(default=None, alias="POLYGON_API_KEY")
    
    # Application Settings
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    max_retries: int = Field(default=3, alias="MAX_RETRIES")
    request_timeout: int = Field(default=30, alias="REQUEST_TIMEOUT")
    
    # Data Settings
    historical_days: int = Field(default=30, alias="HISTORICAL_DAYS")
    top_stocks_count: int = Field(default=100, alias="TOP_STOCKS_COUNT")
    
    # Index Settings
    initial_index_value: float = Field(default=1000.0, alias="INITIAL_INDEX_VALUE")
    rebalance_frequency: str = Field(default="daily", alias="REBALANCE_FREQUENCY")  # daily, weekly, monthly
    
    # Export Settings
    export_directory: str = Field(default="./exports", alias="EXPORT_DIRECTORY")
    max_export_rows: int = Field(default=100000, alias="MAX_EXPORT_ROWS")
    
    # Rate Limiting
    rate_limit_calls: int = Field(default=100, alias="RATE_LIMIT_CALLS")
    rate_limit_period: int = Field(default=3600, alias="RATE_LIMIT_PERIOD")  # 1 hour
    
    @property
    def database_path(self) -> Path:
        """Get the database file path."""
        if self.database_url.startswith("duckdb:///"):
            path_str = self.database_url.replace("duckdb:///", "")
            return Path(path_str)
        else:
            return Path("./data/stock_index.duckdb")
    
    @property
    def redis_connection_kwargs(self) -> dict:
        """Get Redis connection kwargs."""
        kwargs = {
            "host": self.redis_host,
            "port": self.redis_port,
            "db": self.redis_db,
            "decode_responses": True
        }
        if self.redis_password:
            kwargs["password"] = self.redis_password
        return kwargs
    
    def get_cache_key(self, prefix: str, *args) -> str:
        """Generate a cache key with the application prefix."""
        key_parts = [self.cache_prefix, prefix] + [str(arg) for arg in args]
        return ":".join(key_parts)


@lru_cache()
def get_settings() -> Settings:
    """Get cached application settings."""
    return Settings()

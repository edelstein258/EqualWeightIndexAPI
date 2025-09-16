"""
Redis cache manager for application caching.
Handles connection lifecycle, caching strategies, and cache invalidation.
"""
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Union

import redis
from app.core.config import get_settings

logger = logging.getLogger(__name__)


class CacheManager:
    """Manages Redis connections and caching operations."""
    
    def __init__(self):
        self.settings = get_settings()
        # Lazy initialization pattern - only create Redis connection when actually needed
        # to avoid startup failures if Redis is temporarily unavailable
        self._redis: Optional[redis.Redis] = None
        
    def get_redis(self) -> redis.Redis:
        """Get or create Redis connection."""
        if self._redis is None:
            try:
                self._redis = redis.Redis(**self.settings.redis_connection_kwargs)
                # Ping to verify connection before returning - fail fast if Redis is down
                # rather than encountering errors later during actual cache operations
                self._redis.ping()
                logger.info("Connected to Redis successfully")
            except Exception as e:
                logger.error("Failed to connect to Redis: %s", e)
                # Re-raise to let caller handle the failure appropriately
                # (e.g., main.py fallback to in-memory cache)
                raise
        return self._redis
    
    def _serialize_value(self, value: Any) -> str:
        """Serialize value for Redis storage."""
        # Redis only stores strings, so we need to serialize Python objects
        # JSON for complex objects (dicts/lists) to preserve structure
        if isinstance(value, (dict, list)):
            # default=str handles non-JSON serializable objects like Decimals
            # ensure_ascii=False preserves Unicode characters properly
            return json.dumps(value, default=str, ensure_ascii=False)
        # ISO format for dates ensures consistent parsing across timezones
        elif isinstance(value, (datetime, timedelta)):
            return value.isoformat()
        else:
            # Fallback to string for primitives (int, float, str, bool)
            return str(value)
    
    def _deserialize_value(self, value: str, value_type: Optional[str] = None) -> Any:
        """Deserialize value from Redis storage."""
        if not value:
            return None
        
        # Heuristic-based deserialization - try to restore original Python types
        # without requiring explicit type metadata (keeps cache keys simple)
        if value_type == 'json' or (value.startswith('{') or value.startswith('[')):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                # If JSON parsing fails, return as string rather than crashing
                return value
        
        # Attempt numeric conversion first since it's most common for financial data
        try:
            if '.' in value:
                return float(value)
            else:
                return int(value)
        except ValueError:
            pass
        
        # Try datetime parsing for ISO format strings
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
        
        # When all else fails, return as string - better than crashing
        return value
    
    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        """Set a value in cache with optional TTL."""
        try:
            redis_client = self.get_redis()
            # Apply consistent key prefixing to avoid conflicts with other apps using same Redis
            cache_key = self.settings.get_cache_key(key)
            serialized_value = self._serialize_value(value)
            
            # Default TTL from settings ensures we don't cache indefinitely and cause memory issues
            if ttl is None:
                ttl = self.settings.cache_ttl
            
            # Use setex (set with expiry) rather than separate set + expire to avoid race conditions
            result = redis_client.setex(cache_key, ttl, serialized_value)
            logger.debug("Cached key: %s with TTL: %s", cache_key, ttl)
            return result
            
        except Exception as e:
            logger.error("Failed to set cache key %s: %s", key, e)
            return False
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get a value from cache."""
        try:
            redis_client = self.get_redis()
            cache_key = self.settings.get_cache_key(key)
            
            cached_value = redis_client.get(cache_key)
            if cached_value is None:
                # Cache miss is expected behavior, not an error - log at debug level
                logger.debug("Cache miss for key: %s", cache_key)
                return default
            
            logger.debug("Cache hit for key: %s", cache_key)
            # Redis returns bytes, need to decode to string before deserializing
            return self._deserialize_value(cached_value.decode('utf-8'))
            
        except Exception as e:
            # Cache failures should not break the application - return default and log error
            # This allows the app to continue functioning even if Redis goes down
            logger.error("Failed to get cache key %s: %s", key, e)
            return default
    
    def delete(self, key: str) -> bool:
        """Delete a key from cache."""
        try:
            redis_client = self.get_redis()
            cache_key = self.settings.get_cache_key(key)
            
            result = redis_client.delete(cache_key)
            logger.debug("Deleted cache key: %s", cache_key)
            return bool(result)
            
        except Exception as e:
            logger.error("Failed to delete cache key %s: %s", key, e)
            return False
    
    def exists(self, key: str) -> bool:
        """Check if a key exists in cache."""
        try:
            redis_client = self.get_redis()
            cache_key = self.settings.get_cache_key(key)
            
            return bool(redis_client.exists(cache_key))
            
        except Exception as e:
            logger.error("Failed to check cache key existence %s: %s", key, e)
            return False
    
    def get_ttl(self, key: str) -> int:
        """Get TTL for a cache key."""
        try:
            redis_client = self.get_redis()
            cache_key = self.settings.get_cache_key(key)
            
            return redis_client.ttl(cache_key)
            
        except Exception as e:
            logger.error("Failed to get TTL for cache key %s: %s", key, e)
            return -1
    
    def extend_ttl(self, key: str, ttl: int) -> bool:
        """Extend TTL for a cache key."""
        try:
            redis_client = self.get_redis()
            cache_key = self.settings.get_cache_key(key)
            
            result = redis_client.expire(cache_key, ttl)
            logger.debug("Extended TTL for cache key: %s to %s", cache_key, ttl)
            return bool(result)
            
        except Exception as e:
            logger.error("Failed to extend TTL for cache key %s: %s", key, e)
            return False
    
    def delete_pattern(self, pattern: str) -> int:
        """Delete all keys matching a pattern."""
        try:
            redis_client = self.get_redis()
            cache_pattern = self.settings.get_cache_key(pattern)
            
            # WARNING: keys() command scans entire Redis keyspace - can be slow on large datasets
            # but necessary for pattern-based invalidation after index rebuilds
            keys = redis_client.keys(cache_pattern)
            if keys:
                # Batch delete all matching keys in single command for efficiency
                result = redis_client.delete(*keys)
                logger.info("Deleted %s keys matching pattern: %s", result, cache_pattern)
                return result
            return 0
            
        except Exception as e:
            logger.error("Failed to delete keys with pattern %s: %s", pattern, e)
            return 0
    
    def flush_all(self) -> bool:
        """Flush all cache (use with caution)."""
        try:
            redis_client = self.get_redis()
            redis_client.flushdb()
            logger.warning("Flushed entire Redis database")
            return True
            
        except Exception as e:
            logger.error("Failed to flush Redis database: %s", e)
            return False
    
    def get_stats(self) -> Dict[str, Any]:
        """Get Redis statistics."""
        try:
            redis_client = self.get_redis()
            info = redis_client.info()
            
            return {
                'connected_clients': info.get('connected_clients', 0),
                'used_memory': info.get('used_memory_human', '0B'),
                'keyspace_hits': info.get('keyspace_hits', 0),
                'keyspace_misses': info.get('keyspace_misses', 0),
                'total_commands_processed': info.get('total_commands_processed', 0),
                'uptime_in_seconds': info.get('uptime_in_seconds', 0)
            }
            
        except Exception as e:
            logger.error("Failed to get Redis stats: %s", e)
            return {}


# Cache decorators
def cached(ttl: Optional[int] = None, key_prefix: Optional[str] = None):
    """Decorator to cache function results."""
    def decorator(func):
        def wrapper(*args, **kwargs):
            cache = get_cache()
            
            # Build deterministic cache key from function signature
            # Include all args/kwargs so different calls get different cache entries
            key_parts = [key_prefix or func.__name__]
            key_parts.extend([str(arg) for arg in args])
            # Sort kwargs for consistent key generation regardless of parameter order
            key_parts.extend([f"{k}:{v}" for k, v in sorted(kwargs.items())])
            cache_key = ":".join(key_parts)
            
            # Try to get from cache
            cached_result = cache.get(cache_key)
            if cached_result is not None:
                logger.debug("Cache hit for function: %s", func.__name__)
                return cached_result
            
            # Execute function and cache result
            result = func(*args, **kwargs)
            cache.set(cache_key, result, ttl)
            logger.debug("Cached result for function: %s", func.__name__)
            
            return result
        return wrapper
    return decorator


def invalidate_cache(pattern: str):
    """Invalidate cache entries matching pattern."""
    cache = get_cache()
    return cache.delete_pattern(pattern)


# Global cache manager instance - singleton pattern ensures consistent Redis connection
# across the entire application without connection pooling overhead
cache_manager = CacheManager()


def get_cache() -> CacheManager:
    """Get cache manager instance."""
    return cache_manager


# Specific cache key generators for the application
class CacheKeys:
    """Cache key constants and generators."""
    # Centralized key naming prevents cache key collisions and makes invalidation easier
    # These constants ensure consistent naming across the application
    INDEX_PERFORMANCE = "index_performance"
    INDEX_COMPOSITION = "index_composition"
    COMPOSITION_CHANGES = "composition_changes"
    STOCK_DATA = "stock_data"

    @staticmethod
    def index_performance(start_date: str, end_date: str) -> str:
        return f"{CacheKeys.INDEX_PERFORMANCE}:{start_date}:{end_date}"

    @staticmethod
    def index_composition(date: str) -> str:
        return f"{CacheKeys.INDEX_COMPOSITION}:{date}"

    @staticmethod
    def composition_changes(start_date: str, end_date: str) -> str:
        return f"{CacheKeys.COMPOSITION_CHANGES}:{start_date}:{end_date}"

    @staticmethod
    def stock_data(symbol: str, date: str) -> str:
        return f"{CacheKeys.STOCK_DATA}:{symbol}:{date}"

    @staticmethod
    def invalidate_date_range(start_date: str, end_date: str):
        """Invalidate all caches for a date range."""
        cache = get_cache()
        # When index data is rebuilt, we need to invalidate all dependent cached results
        # Pattern matching ensures we catch date ranges that might overlap with the rebuild
        patterns = [
            f"{CacheKeys.INDEX_PERFORMANCE}:*{start_date}*",
            f"{CacheKeys.INDEX_PERFORMANCE}:*{end_date}*",
            f"{CacheKeys.INDEX_COMPOSITION}:{start_date}",
            f"{CacheKeys.INDEX_COMPOSITION}:{end_date}",
            f"{CacheKeys.COMPOSITION_CHANGES}:*{start_date}*",
            f"{CacheKeys.COMPOSITION_CHANGES}:*{end_date}*",
        ]

        # Batch invalidation is more efficient than individual deletes
        total_deleted = 0
        for pattern in patterns:
            total_deleted += cache.delete_pattern(pattern)

        return total_deleted

"""
FastAPI main application.
Entry point for the Equal Weight Index API.
"""
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import structlog

from app.core.config import get_settings
from app.core.database import init_database, check_database_health
from app.core.cache import get_cache
from app.models.schemas import HealthResponse, ErrorResponse
from app.api.routes import api_router

# Configure structured logging for better observability and debugging
# JSON format is essential for log aggregation systems like ELK stack
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,  # Respect Python logging levels
        structlog.stdlib.add_logger_name,  # Include module name for debugging
        structlog.stdlib.add_log_level,    # Include log level in output
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),  # ISO timestamps for consistency
        structlog.processors.StackInfoRenderer(),     # Include stack traces
        structlog.processors.format_exc_info,         # Format exceptions properly
        structlog.processors.UnicodeDecoder(),        # Handle international characters
        structlog.processors.JSONRenderer()           # JSON output for log parsing
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,  # Performance optimization
)

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    settings = get_settings()
    
    # Startup - Initialize all dependencies before accepting requests
    logger.info("Starting Equal Weight Index API", version=settings.api_version)
    
    try:
        # Initialize database schema - must happen before any API calls
        logger.info("Initializing database...")
        init_database()
        
        # Verify cache connectivity early to fail fast if Redis is misconfigured
        logger.info("Testing cache connection...")
        cache = get_cache()
        cache.set("startup_test", "ok", ttl=60)
        
        # Ensure export directory exists to prevent runtime errors during data exports
        export_dir = Path(settings.export_directory)
        export_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info("Application startup completed successfully")
        
    except Exception as e:
        # Fail fast on startup errors - better than accepting requests that will fail
        logger.error("Failed to initialize application", error=str(e))
        sys.exit(1)
    
    yield
    
    # Shutdown
    logger.info("Shutting down Equal Weight Index API")


# Create FastAPI app with metadata from configuration
# Centralized settings ensure consistency across environments
settings = get_settings()
app = FastAPI(
    title=settings.api_title,
    description=settings.api_description,
    version=settings.api_version,
    lifespan=lifespan,  # Handle startup/shutdown logic
    docs_url="/docs",   # Swagger UI for API testing
    redoc_url="/redoc"  # Alternative API documentation
)

# Configure CORS for cross-origin requests from web frontends
# WARNING: Permissive settings for development - tighten for production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],      # SECURITY: Restrict to specific domains in production
    allow_credentials=True,   # Allow cookies/auth headers
    allow_methods=["*"],      # Allow all HTTP methods
    allow_headers=["*"],      # Allow all headers
)


# Global exception handler prevents unhandled exceptions from crashing the API
# Provides consistent error format and logs details for debugging
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler."""
    # Log full exception details for debugging while hiding sensitive info from client
    logger.error(
        "Unhandled exception",
        path=request.url.path,
        method=request.method,
        error=str(exc),
        exc_info=exc  # Include full traceback in logs
    )
    
    # Return sanitized error response to client
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            message="Internal server error",
            error_code="INTERNAL_ERROR",
            details={"path": str(request.url.path), "method": request.method}
        ).dict()
    )


# Health check endpoint for monitoring and load balancer health checks
# Essential for production deployment and troubleshooting
@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    """Check the health status of the application and its dependencies."""
    try:
        # Test database connectivity and core table availability
        db_health = await check_database_health()
        
        # Test cache connectivity - failure should not prevent API operation
        cache_health = {}
        try:
            cache = get_cache()
            cache_stats = cache.get_stats()
            cache_health = {
                "status": "healthy",
                "stats": cache_stats
            }
        except Exception as e:
            # Cache failure is non-fatal - API can operate without cache
            cache_health = {
                "status": "unhealthy",
                "error": str(e)
            }
        
        # Overall status reflects critical dependencies only
        # Cache failure doesn't mark overall status as unhealthy
        overall_status = "healthy"
        if db_health.get("status") != "healthy":
            overall_status = "unhealthy"
        
        return HealthResponse(
            status=overall_status,
            database=db_health,
            cache=cache_health,
            version=settings.api_version
        )
        
    except Exception as e:
        logger.error("Health check failed", error=str(e))
        return HealthResponse(
            status="unhealthy",
            database={"status": "unknown", "error": str(e)},
            cache={"status": "unknown", "error": str(e)},
            version=settings.api_version
        )


# Include API routes with versioned prefix for backwards compatibility
# v1 prefix allows future API versions without breaking existing clients
app.include_router(api_router, prefix="/api/v1")


# Root endpoint provides API discovery information
# Helps developers and monitoring tools understand the API structure
@app.get("/", tags=["Root"])
async def root():
    """Root endpoint with API information."""
    return {
        "name": settings.api_title,
        "version": settings.api_version,
        "description": settings.api_description,
        "docs_url": "/docs",      # Swagger UI
        "health_url": "/health"   # Health check
    }


# Direct script execution for development - production should use external ASGI server
if __name__ == "__main__":
    import uvicorn
    
    # Uvicorn configuration from settings for consistency
    uvicorn.run(
        "app.main:app",                    # App module path
        host=settings.api_host,            # Bind address
        port=settings.api_port,            # Bind port  
        reload=settings.api_reload,        # Auto-reload on code changes
        log_level=settings.log_level.lower()  # Match app logging level
    )

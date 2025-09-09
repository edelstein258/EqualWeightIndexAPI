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

# Configure structured logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    settings = get_settings()
    
    # Startup
    logger.info("Starting Equal Weight Index API", version=settings.api_version)
    
    try:
        # Initialize database
        logger.info("Initializing database...")
        init_database()
        
        # Test cache connection
        logger.info("Testing cache connection...")
        cache = get_cache()
        cache.set("startup_test", "ok", ttl=60)
        
        # Create export directory if it doesn't exist
        export_dir = Path(settings.export_directory)
        export_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info("Application startup completed successfully")
        
    except Exception as e:
        logger.error("Failed to initialize application", error=str(e))
        sys.exit(1)
    
    yield
    
    # Shutdown
    logger.info("Shutting down Equal Weight Index API")


# Create FastAPI app
settings = get_settings()
app = FastAPI(
    title=settings.api_title,
    description=settings.api_description,
    version=settings.api_version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler."""
    logger.error(
        "Unhandled exception",
        path=request.url.path,
        method=request.method,
        error=str(exc),
        exc_info=exc
    )
    
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            message="Internal server error",
            error_code="INTERNAL_ERROR",
            details={"path": str(request.url.path), "method": request.method}
        ).dict()
    )


# Health check endpoint
@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    """Check the health status of the application and its dependencies."""
    try:
        # Check database health
        db_health = await check_database_health()
        
        # Check cache health
        cache_health = {}
        try:
            cache = get_cache()
            cache_stats = cache.get_stats()
            cache_health = {
                "status": "healthy",
                "stats": cache_stats
            }
        except Exception as e:
            cache_health = {
                "status": "unhealthy",
                "error": str(e)
            }
        
        # Determine overall status
        overall_status = "healthy"
        if db_health.get("status") != "healthy" or cache_health.get("status") != "healthy":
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


# Include API routes
app.include_router(api_router, prefix="/api/v1")


# Root endpoint
@app.get("/", tags=["Root"])
async def root():
    """Root endpoint with API information."""
    return {
        "name": settings.api_title,
        "version": settings.api_version,
        "description": settings.api_description,
        "docs_url": "/docs",
        "health_url": "/health"
    }


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.api_reload,
        log_level=settings.log_level.lower()
    )

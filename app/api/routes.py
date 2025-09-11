"""
API routes for the Equal Weight Index API.
Contains all endpoint definitions and route handlers.
"""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from fastapi.responses import FileResponse
import structlog

from app.models.schemas import (
    BuildIndexRequest, BuildIndexResponse,
    IndexPerformanceResponse, IndexCompositionResponse,
    CompositionChangesResponse, ExportDataRequest, ExportDataResponse
)
from app.core.database import get_db, DatabaseManager
from app.core.cache import get_cache, CacheManager
from app.services.index_service import IndexConstructionService
from app.services.data_service import DataRetrievalService
from app.services.export_service import ExportService

logger = structlog.get_logger(__name__)

# Create main API router - centralized routing for better organization
# All endpoints are grouped here for consistent middleware application
api_router = APIRouter()


# Index Construction Endpoints - Core business logic endpoints
# POST method used because this operation modifies database state
@api_router.post("/build-index", response_model=BuildIndexResponse, tags=["Index Construction"])
async def build_index(
    request: BuildIndexRequest,
    db: DatabaseManager = Depends(get_db)  # Dependency injection for database
):
    """
    Build the equal-weighted index for the specified date range.
    
    This endpoint constructs the index dynamically by:
    1. Selecting the top 100 stocks by market cap for each date
    2. Assigning equal weights (1% each)
    3. Calculating performance metrics
    4. Detecting composition changes
    """
    try:
        logger.info("Building index", start_date=request.start_date, end_date=request.end_date)
        
        # Business logic separated into service layer for testability and reuse
        index_service = IndexConstructionService(db=db)
        
        # Default end_date to start_date for single-day builds - common use case
        end_date = request.end_date or request.start_date
        
        # Delegate complex business logic to service layer
        # Async because index building can be time-consuming for large date ranges
        result = await index_service.build_index_for_date_range(
            start_date=request.start_date,
            end_date=end_date,
            force_rebuild=request.force_rebuild
        )
        
        # Convert service result to appropriate HTTP status codes
        if not result["success"]:
            raise HTTPException(status_code=500, detail=f"Index construction failed: {result.get('error', 'Unknown error')}")
        
        # Return structured response with operation metrics for client feedback
        return BuildIndexResponse(
            message="Index construction completed successfully",
            dates_processed=result["dates_processed"],
            compositions_created=result["compositions_created"],
            performance_records_created=result["performance_records_created"],
            changes_detected=result["changes_detected"]
        )
        
    except Exception as e:
        logger.error("Failed to build index", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to build index: {str(e)}")


# Index Retrieval Endpoints - Read-only data access endpoints
# GET method appropriate for data retrieval without side effects
@api_router.get("/index-performance", response_model=IndexPerformanceResponse, tags=["Index Data"])
async def get_index_performance(
    start_date: date = Query(..., description="Start date for performance data"),
    end_date: date = Query(..., description="End date for performance data"),
    db: DatabaseManager = Depends(get_db),
    cache: CacheManager = Depends(get_cache)  # Cache injection for performance optimization
):
    """
    Get index performance data for the specified date range.
    
    Returns daily index values, returns, and cumulative performance metrics.
    Results are cached for improved performance.
    """
    try:
        # Input validation at API layer before hitting business logic
        if end_date < start_date:
            raise HTTPException(status_code=400, detail="End date must be after start date")
        
        logger.info("Getting index performance", start_date=start_date, end_date=end_date)
        
        # Inject both database and cache dependencies for optimal performance
        data_service = DataRetrievalService(db=db, cache=cache)
        
        # Service layer handles caching logic transparently
        result = await data_service.get_index_performance(start_date, end_date)
        
        # 404 for not found data is more semantically correct than 500
        if not result["success"]:
            raise HTTPException(status_code=404, detail=f"Performance data not found: {result.get('error', 'No data available')}")
        
        return IndexPerformanceResponse(
            message="Performance data retrieved successfully",
            performance=result["performance"],
            start_date=result["start_date"],
            end_date=result["end_date"],
            total_records=result["total_records"]
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get performance data", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get performance data: {str(e)}")


@api_router.get("/index-composition", response_model=IndexCompositionResponse, tags=["Index Data"])
async def get_index_composition(
    date: date = Query(..., description="Date for composition data"),
    db: DatabaseManager = Depends(get_db),
    cache: CacheManager = Depends(get_cache)
):
    """
    Get index composition (100 stocks) for a specific date.
    
    Returns the complete list of stocks in the index with their weights,
    market caps, and other relevant data.
    """
    try:
        logger.info("Getting index composition", date=date)
        
        # Initialize data retrieval service
        data_service = DataRetrievalService(db=db, cache=cache)
        
        # Get composition data
        result = await data_service.get_index_composition(date)
        
        if not result["success"]:
            raise HTTPException(status_code=404, detail=f"Composition data not found: {result.get('error', 'No data available')}")
        
        return IndexCompositionResponse(
            message="Composition data retrieved successfully",
            composition=result["composition"],
            date=result["date"],
            total_stocks=result["total_stocks"]
        )
        
    except Exception as e:
        logger.error("Failed to get composition data", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get composition data: {str(e)}")


@api_router.get("/composition-changes", response_model=CompositionChangesResponse, tags=["Index Data"])
async def get_composition_changes(
    start_date: date = Query(..., description="Start date for composition changes"),
    end_date: date = Query(..., description="End date for composition changes"),
    db: DatabaseManager = Depends(get_db),
    cache: CacheManager = Depends(get_cache)
):
    """
    Get composition changes for the specified date range.
    
    Returns all dates when the index composition changed, including
    which stocks entered/exited and their rankings.
    """
    try:
        if end_date < start_date:
            raise HTTPException(status_code=400, detail="End date must be after start date")
        
        logger.info("Getting composition changes", start_date=start_date, end_date=end_date)
        
        # Initialize data retrieval service
        data_service = DataRetrievalService(db=db, cache=cache)
        
        # Get composition changes data
        result = await data_service.get_composition_changes(start_date, end_date)
        
        if not result["success"]:
            raise HTTPException(status_code=404, detail=f"Composition changes not found: {result.get('error', 'No data available')}")
        
        return CompositionChangesResponse(
            message="Composition changes retrieved successfully",
            changes=result["changes"],
            start_date=result["start_date"],
            end_date=result["end_date"],
            total_changes=result["total_changes"],
            summary=result["summary"]
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get composition changes", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get composition changes: {str(e)}")


# Data Export Endpoint - File generation endpoints
# POST used because export creates server-side resources (files)
@api_router.post("/export-data", response_model=ExportDataResponse, tags=["Data Export"])
async def export_data(
    request: ExportDataRequest,
    db: DatabaseManager = Depends(get_db)
):
    """
    Export index data to Excel format.
    
    Exports performance data, compositions, and composition changes
    to a well-formatted Excel file with multiple sheets.
    """
    try:
        # Structured logging with relevant context for troubleshooting
        logger.info(
            "Exporting data",
            start_date=request.start_date,
            end_date=request.end_date,
            format=request.file_format
        )
        
        # Export service handles complex file generation logic
        export_service = ExportService(db=db)
        
        # Pass through all user preferences for flexible export options
        result = export_service.export_data(
            start_date=request.start_date,
            end_date=request.end_date,
            include_performance=request.include_performance,
            include_compositions=request.include_compositions,
            include_changes=request.include_changes,
        )
        
        return ExportDataResponse(
            message="Export completed successfully",
            export_file=result["export_file"],
            file_size=result["file_size"],
            records_exported=result["records_exported"]
        )
        
    except Exception as e:
        logger.error("Failed to export data", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to export data: {str(e)}")


@api_router.get("/download-export/{filename}", tags=["Data Export"])
async def download_export(filename: str):
    """
    Download an exported file.
    
    Returns the specified export file for download.
    """
    try:
        # TODO: Critical security considerations needed:
        # 1. Path traversal attack prevention (../../etc/passwd)
        # 2. File existence validation
        # 3. Access control (user can only download their own files)
        # 4. File type validation
        
        raise HTTPException(status_code=501, detail="File download not yet implemented")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to download export", filename=filename, error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to download file: {str(e)}")


# Utility Endpoints - Administrative and debugging endpoints
# Useful for monitoring and troubleshooting in production
@api_router.get("/cache/stats", tags=["Utilities"])
async def get_cache_stats(cache: CacheManager = Depends(get_cache)):
    """Get cache statistics and health information."""
    try:
        # Expose cache metrics for monitoring and performance tuning
        stats = cache.get_stats()
        return {
            "success": True,
            "cache_stats": stats,
            "timestamp": datetime.now()  # Include timestamp for trend analysis
        }
    except Exception as e:
        logger.error("Failed to get cache stats", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get cache stats: {str(e)}")


@api_router.post("/cache/clear", tags=["Utilities"])
async def clear_cache(
    pattern: Optional[str] = Query(None, description="Pattern to match for selective clearing"),
    cache: CacheManager = Depends(get_cache)
):
    """Clear cache entries. Use with caution."""
    try:
        # Pattern-based clearing allows surgical cache invalidation
        # Full flush is dangerous in production but useful for development
        if pattern:
            cleared = cache.delete_pattern(pattern)
            message = f"Cleared {cleared} cache entries matching pattern: {pattern}"
        else:
            # WARNING: Full cache flush affects all application performance
            cache.flush_all()
            message = "Cleared entire cache"
        
        logger.info("Cache cleared", pattern=pattern)
        return {
            "success": True,
            "message": message,
            "timestamp": datetime.now()
        }
        
    except Exception as e:
        logger.error("Failed to clear cache", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to clear cache: {str(e)}")


@api_router.get("/database/stats", tags=["Utilities"])
async def get_database_stats(db: DatabaseManager = Depends(get_db)):
    """Get database statistics and table information."""
    try:
        # Check all core tables for comprehensive health monitoring
        tables = ['stocks', 'daily_stock_data', 'index_compositions', 'index_performance', 'composition_changes']
        stats = {}
        
        for table in tables:
            try:
                info = db.get_table_info(table)
                stats[table] = {
                    "row_count": info['row_count'],    # Key metric for data availability
                    "columns": len(info['columns'])    # Schema validation
                }
            except Exception as e:
                # Individual table failures don't crash entire endpoint
                stats[table] = {"error": str(e)}
        
        return {
            "success": True,
            "database_stats": stats,
            "timestamp": datetime.now()
        }
        
    except Exception as e:
        logger.error("Failed to get database stats", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get database stats: {str(e)}")

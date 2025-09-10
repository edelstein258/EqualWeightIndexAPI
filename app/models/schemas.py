"""
Pydantic models for API request/response data structures.
Defines data validation and serialization schemas.
"""
from datetime import date as Date, datetime
from decimal import Decimal
from typing import List, Optional, Union

from pydantic import BaseModel, Field, validator


# Base models
class BaseResponse(BaseModel):
    """Base response model with common fields."""
    success: bool = True
    message: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.now)


class ErrorResponse(BaseResponse):
    """Error response model."""
    success: bool = False
    error_code: Optional[str] = None
    details: Optional[dict] = None


# Stock-related models
class StockInfo(BaseModel):
    """Stock information model."""
    symbol: str = Field(..., description="Stock ticker symbol")
    company_name: Optional[str] = Field(None, description="Company name")
    sector: Optional[str] = Field(None, description="Business sector")
    industry: Optional[str] = Field(None, description="Industry classification")
    country: str = Field(default="US", description="Country code")


class DailyStockData(BaseModel):
    """Daily stock price and market cap data."""
    symbol: str = Field(..., description="Stock ticker symbol")
    date: Date = Field(..., description="Trading date")
    open_price: Optional[Decimal] = Field(None, description="Opening price")
    high_price: Optional[Decimal] = Field(None, description="High price")
    low_price: Optional[Decimal] = Field(None, description="Low price")
    close_price: Decimal = Field(..., description="Closing price")
    adjusted_close: Optional[Decimal] = Field(None, description="Adjusted closing price")
    volume: Optional[int] = Field(None, description="Trading volume")
    shares_outstanding: Optional[int] = Field(None, description="Shares outstanding")
    market_cap: Decimal = Field(..., description="Market capitalization")
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v),
            Date: lambda v: v.isoformat()
        }


# Index-related models
class IndexComposition(BaseModel):
    """Index composition for a specific date."""
    date: Date = Field(..., description="Composition date")
    symbol: str = Field(..., description="Stock ticker symbol")
    company_name: Optional[str] = Field(None, description="Company name")
    sector: Optional[str] = Field(None, description="Business sector")
    rank_by_market_cap: int = Field(..., description="Rank by market cap (1-100)")
    market_cap: Decimal = Field(..., description="Market capitalization")
    weight: Decimal = Field(..., description="Equal weight (typically 0.01)")
    price: Decimal = Field(..., description="Stock price at composition date")
    shares_in_index: Decimal = Field(..., description="Number of shares in index")
    notional_value: Decimal = Field(..., description="Notional value of position")
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v),
            Date: lambda v: v.isoformat()
        }


class IndexPerformance(BaseModel):
    """Index performance data."""
    date: Date = Field(..., description="Performance date")
    index_value: Decimal = Field(..., description="Index level")
    daily_return: Optional[Decimal] = Field(None, description="Daily return percentage")
    cumulative_return: Optional[Decimal] = Field(None, description="Cumulative return from inception")
    total_market_cap: Decimal = Field(..., description="Total market cap of index components")
    total_notional_value: Decimal = Field(..., description="Total notional value of index")
    number_of_stocks: int = Field(default=100, description="Number of stocks in index")
    volatility: Optional[Decimal] = Field(None, description="Rolling 30-day volatility")
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v),
            Date: lambda v: v.isoformat()
        }


class CompositionChange(BaseModel):
    """Index composition change record."""
    date: Date = Field(..., description="Change date")
    symbol: str = Field(..., description="Stock ticker symbol")
    action: str = Field(..., description="Action: ENTER or EXIT")
    previous_rank: Optional[int] = Field(None, description="Previous rank (for exits)")
    new_rank: Optional[int] = Field(None, description="New rank (for entries)")
    market_cap: Optional[Decimal] = Field(None, description="Market capitalization")
    replaced_symbol: Optional[str] = Field(None, description="Symbol that was replaced")
    reason: Optional[str] = Field(None, description="Reason for change")
    
    @validator('action')
    def validate_action(cls, v):
        if v not in ['ENTER', 'EXIT']:
            raise ValueError('Action must be ENTER or EXIT')
        return v
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v),
            Date: lambda v: v.isoformat()
        }


# Request models
class BuildIndexRequest(BaseModel):
    """Request model for building index."""
    start_date: Date = Field(..., description="Start date for index construction")
    end_date: Optional[Date] = Field(None, description="End date for index construction (optional)")
    force_rebuild: bool = Field(default=False, description="Force rebuild even if data exists")
    
    @validator('end_date')
    def validate_end_date(cls, v, values):
        if v and 'start_date' in values and v < values['start_date']:
            raise ValueError('End date must be after start date')
        return v
    
    class Config:
        json_encoders = {
            Date: lambda v: v.isoformat()
        }


class ExportDataRequest(BaseModel):
    """Request model for data export."""
    start_date: Optional[Date] = Field(None, description="Start date for export")
    end_date: Optional[Date] = Field(None, description="End date for export")
    include_performance: bool = Field(default=True, description="Include performance data")
    include_compositions: bool = Field(default=True, description="Include composition data")
    include_changes: bool = Field(default=True, description="Include composition changes")
    file_format: str = Field(default="xlsx", description="Export file format")
    
    @validator('file_format')
    def validate_file_format(cls, v):
        if v not in ['xlsx', 'csv']:
            raise ValueError('File format must be xlsx or csv')
        return v
    
    @validator('end_date')
    def validate_end_date(cls, v, values):
        if v and 'start_date' in values and values['start_date'] and v < values['start_date']:
            raise ValueError('End date must be after start date')
        return v
    
    class Config:
        json_encoders = {
            Date: lambda v: v.isoformat()
        }


# Response models
class BuildIndexResponse(BaseResponse):
    """Response model for build index operation."""
    dates_processed: List[str] = Field(default=[], description="Dates processed")
    compositions_created: int = Field(default=0, description="Number of compositions created")
    performance_records_created: int = Field(default=0, description="Number of performance records created")
    changes_detected: int = Field(default=0, description="Number of composition changes detected")


class IndexPerformanceResponse(BaseResponse):
    """Response model for index performance data."""
    performance: List[IndexPerformance] = Field(default=[], description="Performance data")
    start_date: str = Field(..., description="Start date of data")
    end_date: str = Field(..., description="End date of data")
    total_records: int = Field(..., description="Total number of records")


class IndexCompositionResponse(BaseResponse):
    """Response model for index composition data."""
    composition: List[IndexComposition] = Field(default=[], description="Composition data")
    date: str = Field(..., description="Composition date")
    total_stocks: int = Field(..., description="Total number of stocks")


class CompositionChangesResponse(BaseResponse):
    """Response model for composition changes data."""
    changes: List[CompositionChange] = Field(default=[], description="Composition changes")
    start_date: str = Field(..., description="Start date of data")
    end_date: str = Field(..., description="End date of data")
    total_changes: int = Field(..., description="Total number of changes")
    summary: dict = Field(default={}, description="Summary statistics")


class ExportDataResponse(BaseResponse):
    """Response model for data export operation."""
    export_file: str = Field(..., description="Path to exported file")
    file_size: int = Field(..., description="File size in bytes")
    records_exported: dict = Field(default={}, description="Number of records exported by type")


class HealthResponse(BaseModel):
    """Response model for health check."""
    status: str = Field(..., description="Overall system status")
    timestamp: datetime = Field(default_factory=datetime.now)
    database: dict = Field(default={}, description="Database health")
    cache: dict = Field(default={}, description="Cache health")
    version: str = Field(default="1.0.0", description="API version")


# Utility models for aggregations and analytics
class PerformanceAnalytics(BaseModel):
    """Performance analytics model."""
    total_return: Decimal = Field(..., description="Total return percentage")
    annualized_return: Optional[Decimal] = Field(None, description="Annualized return percentage")
    volatility: Optional[Decimal] = Field(None, description="Volatility percentage")
    sharpe_ratio: Optional[Decimal] = Field(None, description="Sharpe ratio")
    max_drawdown: Optional[Decimal] = Field(None, description="Maximum drawdown percentage")
    best_day: Optional[Decimal] = Field(None, description="Best single day return")
    worst_day: Optional[Decimal] = Field(None, description="Worst single day return")
    positive_days: Optional[int] = Field(None, description="Number of positive return days")
    total_days: Optional[int] = Field(None, description="Total trading days")
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v)
        }


class SectorAllocation(BaseModel):
    """Sector allocation model."""
    sector: str = Field(..., description="Sector name")
    weight: Decimal = Field(..., description="Sector weight in index")
    stock_count: int = Field(..., description="Number of stocks in sector")
    avg_market_cap: Decimal = Field(..., description="Average market cap in sector")
    
    class Config:
        json_encoders = {
            Decimal: lambda v: float(v)
        }

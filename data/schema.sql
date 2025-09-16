-- Equal Weight Index Database Schema - DuckDB Optimized
-- Tables for stock metadata, daily prices, index compositions and performance

-- Date-wise stock metadata table
-- This table stores stock metadata for each date to handle composition changes
CREATE TABLE IF NOT EXISTS stocks (
    symbol VARCHAR(10) NOT NULL,
    date DATE NOT NULL,
    company_name VARCHAR(255),
    sector VARCHAR(100),
    industry VARCHAR(100),
    market_cap DECIMAL(20, 2) NOT NULL,
    shares_outstanding BIGINT,
    sp500_weight DECIMAL(8, 6), -- Weight in S&P 500 index
    sp500_rank INTEGER, -- Rank by market cap in S&P 500
    country VARCHAR(50) DEFAULT 'US',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    PRIMARY KEY (symbol, date)
);

-- Daily stock price and market cap data
-- Using DuckDB's efficient date and decimal types
CREATE TABLE IF NOT EXISTS daily_stock_data (
    symbol VARCHAR(10) NOT NULL,
    date DATE NOT NULL,
    open_price DECIMAL(12, 4),
    high_price DECIMAL(12, 4),
    low_price DECIMAL(12, 4),
    close_price DECIMAL(12, 4) NOT NULL,
    adjusted_close DECIMAL(12, 4),
    volume BIGINT,
    shares_outstanding BIGINT,
    market_cap DECIMAL(20, 2) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    PRIMARY KEY (symbol, date)
);

-- Index compositions - which stocks are in the index on each date
CREATE TABLE IF NOT EXISTS index_compositions (
    date DATE NOT NULL,
    symbol VARCHAR(10) NOT NULL,
    rank_by_market_cap INTEGER NOT NULL, -- 1 to 100
    market_cap DECIMAL(20, 2) NOT NULL,
    weight DECIMAL(8, 6) NOT NULL DEFAULT 0.01, -- Equal weight = 1/100
    price DECIMAL(12, 4) NOT NULL,
    shares_in_index DECIMAL(18, 6) NOT NULL, -- Calculated shares for equal weighting
    notional_value DECIMAL(18, 2) NOT NULL, -- Equal notional amount per stock
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    PRIMARY KEY (date, symbol)
);

-- Index performance data - simplified to essential fields only
CREATE TABLE IF NOT EXISTS index_performance (
    date DATE NOT NULL PRIMARY KEY,
    daily_return DECIMAL(12, 8), -- Daily percentage return
    cumulative_return DECIMAL(12, 8), -- Cumulative return from inception
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Composition changes tracking
CREATE TABLE IF NOT EXISTS composition_changes (
    date DATE NOT NULL,
    symbol VARCHAR(10) NOT NULL,
    action VARCHAR(10) NOT NULL CHECK (action IN ('ENTER', 'EXIT')),
    previous_rank INTEGER, -- For stocks exiting
    new_rank INTEGER, -- For stocks entering
    market_cap DECIMAL(20, 2),
    replaced_symbol VARCHAR(10), -- Symbol that was replaced (for ENTER actions)
    reason VARCHAR(255), -- Why the change occurred
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    PRIMARY KEY (date, symbol, action)
);

-- DuckDB specific indexes and optimizations
-- Create indexes for analytical queries
CREATE INDEX idx_stocks_date ON stocks(date);
CREATE INDEX idx_stocks_symbol ON stocks(symbol);
CREATE INDEX idx_stocks_market_cap_date ON stocks(market_cap DESC, date);
CREATE INDEX idx_stocks_sp500_rank ON stocks(date, sp500_rank);

CREATE INDEX idx_daily_stock_data_date ON daily_stock_data(date);
CREATE INDEX idx_daily_stock_data_symbol ON daily_stock_data(symbol);
CREATE INDEX idx_daily_stock_data_market_cap_date ON daily_stock_data(market_cap DESC, date);

CREATE INDEX idx_index_compositions_date ON index_compositions(date);
CREATE INDEX idx_index_compositions_rank ON index_compositions(date, rank_by_market_cap);

CREATE INDEX idx_composition_changes_date ON composition_changes(date);
CREATE INDEX idx_composition_changes_symbol ON composition_changes(symbol);

-- Materialized views for common analytical queries
-- Note: DuckDB doesn't support materialized views, so these are regular views
-- but DuckDB is fast enough for real-time computation

-- View to get top 100 stocks by market cap for any date
CREATE VIEW latest_top_100_stocks AS
SELECT 
    s.*,
    d.close_price,
    d.volume,
    s.sp500_rank as rank
FROM stocks s
JOIN daily_stock_data d ON s.symbol = d.symbol AND s.date = d.date
WHERE s.sp500_rank <= 100
ORDER BY s.date DESC, s.sp500_rank ASC;

-- View for index composition with stock metadata
CREATE VIEW index_composition_detailed AS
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
    ic.notional_value,
    (ic.market_cap / SUM(ic.market_cap) OVER (PARTITION BY ic.date)) * 100 as actual_weight_pct
FROM index_compositions ic
JOIN stocks s ON ic.symbol = s.symbol AND ic.date = s.date;

-- View for performance analytics - simplified to only required fields
CREATE VIEW index_performance_analytics AS
SELECT 
    ip.date,
    ip.daily_return,
    ip.cumulative_return
FROM index_performance ip;

-- View for composition change summary
CREATE VIEW composition_changes_summary AS
SELECT 
    cc.date,
    COUNT(CASE WHEN cc.action = 'ENTER' THEN 1 END) as stocks_entered,
    COUNT(CASE WHEN cc.action = 'EXIT' THEN 1 END) as stocks_exited,
    COUNT(*) / 2 as total_changes, -- Each change creates 2 records (ENTER + EXIT)
    STRING_AGG(
        CASE WHEN cc.action = 'ENTER' 
        THEN cc.symbol || ' (entered at rank ' || cc.new_rank || ')' 
        END, ', '
    ) as entered_stocks,
    STRING_AGG(
        CASE WHEN cc.action = 'EXIT' 
        THEN cc.symbol || ' (exited from rank ' || cc.previous_rank || ')' 
        END, ', '
    ) as exited_stocks
FROM composition_changes cc
GROUP BY cc.date
ORDER BY cc.date DESC;

-- Macro for equal weight calculation
CREATE MACRO equal_weight_shares(notional_amount, stock_price) AS (
    notional_amount / stock_price
);

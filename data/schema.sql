-- Equal Weight Index Database Schema - DuckDB Optimized
-- Tables for stock metadata, daily prices, index compositions and performance

-- Stock metadata table
CREATE TABLE IF NOT EXISTS stocks (
    symbol VARCHAR(10) PRIMARY KEY,
    company_name VARCHAR(255),
    sector VARCHAR(100),
    industry VARCHAR(100),
    market_cap DECIMAL(20, 2),
    country VARCHAR(50) DEFAULT 'US',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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

-- Index performance data
CREATE TABLE IF NOT EXISTS index_performance (
    date DATE NOT NULL PRIMARY KEY,
    index_value DECIMAL(18, 6) NOT NULL, -- Index level (starts at 100 or 1000)
    daily_return DECIMAL(12, 8), -- Daily percentage return
    cumulative_return DECIMAL(12, 8), -- Cumulative return from inception
    total_market_cap DECIMAL(25, 2), -- Sum of market caps of all 100 stocks
    total_notional_value DECIMAL(25, 2), -- Total notional value of index
    number_of_stocks INTEGER DEFAULT 100,
    volatility DECIMAL(10, 6), -- Rolling 30-day volatility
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
WITH ranked_stocks AS (
    SELECT 
        d.*,
        s.company_name,
        s.sector,
        s.industry,
        ROW_NUMBER() OVER (PARTITION BY d.date ORDER BY d.market_cap DESC) as rank
    FROM daily_stock_data d
    JOIN stocks s ON d.symbol = s.symbol
)
SELECT * FROM ranked_stocks WHERE rank <= 100;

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
JOIN stocks s ON ic.symbol = s.symbol;

-- View for performance analytics
CREATE VIEW index_performance_analytics AS
SELECT 
    ip.date,
    ip.index_value,
    ip.daily_return,
    ip.cumulative_return,
    ip.total_market_cap,
    ip.number_of_stocks,
    ip.volatility,
    -- Moving averages
    AVG(ip.daily_return) OVER (
        ORDER BY ip.date 
        ROWS BETWEEN 29 PRECEDING AND CURRENT ROW
    ) as avg_30d_return,
    AVG(ip.index_value) OVER (
        ORDER BY ip.date 
        ROWS BETWEEN 29 PRECEDING AND CURRENT ROW
    ) as sma_30d,
    -- Performance metrics
    LAG(ip.index_value, 1) OVER (ORDER BY ip.date) as prev_day_value,
    LAG(ip.index_value, 7) OVER (ORDER BY ip.date) as week_ago_value,
    LAG(ip.index_value, 30) OVER (ORDER BY ip.date) as month_ago_value,
    -- Returns
    (ip.index_value / LAG(ip.index_value, 7) OVER (ORDER BY ip.date) - 1) * 100 as weekly_return,
    (ip.index_value / LAG(ip.index_value, 30) OVER (ORDER BY ip.date) - 1) * 100 as monthly_return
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

-- Function to calculate index return between two dates
CREATE MACRO index_return_between_dates(start_date, end_date) AS (
    WITH start_value AS (
        SELECT index_value FROM index_performance WHERE date = start_date
    ),
    end_value AS (
        SELECT index_value FROM index_performance WHERE date = end_date
    )
    SELECT (ev.index_value / sv.index_value - 1) * 100 as return_pct
    FROM start_value sv, end_value ev
);

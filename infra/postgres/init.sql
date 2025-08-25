-- Crypto AI Trading Platform Database Schema
-- Initialize TimescaleDB extension and create tables

-- Enable TimescaleDB extension (if available)
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

-- Create OHLCV table for candlestick data
CREATE TABLE IF NOT EXISTS ohlcv (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    timeframe VARCHAR(10) NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    open DECIMAL(20, 8) NOT NULL,
    high DECIMAL(20, 8) NOT NULL,
    low DECIMAL(20, 8) NOT NULL,
    close DECIMAL(20, 8) NOT NULL,
    volume DECIMAL(20, 8) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(symbol, timeframe, timestamp)
);

-- Create hypertable for OHLCV (TimescaleDB)
SELECT create_hypertable('ohlcv', 'timestamp', if_not_exists => TRUE);

-- Create trades table for individual trade data
CREATE TABLE IF NOT EXISTS trades (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    price DECIMAL(20, 8) NOT NULL,
    quantity DECIMAL(20, 8) NOT NULL,
    side VARCHAR(10) NOT NULL, -- 'buy' or 'sell'
    trade_id VARCHAR(50),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create hypertable for trades (TimescaleDB)
SELECT create_hypertable('trades', 'timestamp', if_not_exists => TRUE);

-- Create orderbook snapshots table
CREATE TABLE IF NOT EXISTS orderbook (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    best_bid DECIMAL(20, 8) NOT NULL,
    best_ask DECIMAL(20, 8) NOT NULL,
    bid_quantity DECIMAL(20, 8) NOT NULL,
    ask_quantity DECIMAL(20, 8) NOT NULL,
    spread_bps DECIMAL(10, 4) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create hypertable for orderbook (TimescaleDB)
SELECT create_hypertable('orderbook', 'timestamp', if_not_exists => TRUE);

-- Create positions table for tracking open positions
CREATE TABLE IF NOT EXISTS positions (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    side VARCHAR(10) NOT NULL, -- 'long' or 'short'
    size DECIMAL(20, 8) NOT NULL,
    entry_price DECIMAL(20, 8) NOT NULL,
    stop_loss DECIMAL(20, 8),
    take_profit DECIMAL(20, 8),
    leverage DECIMAL(5, 2) NOT NULL,
    strategy VARCHAR(50) NOT NULL,
    opened_at TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ,
    pnl DECIMAL(20, 8),
    fees DECIMAL(20, 8) DEFAULT 0,
    status VARCHAR(20) DEFAULT 'open', -- 'open', 'closed', 'cancelled'
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create orders table for tracking all orders
CREATE TABLE IF NOT EXISTS orders (
    id BIGSERIAL PRIMARY KEY,
    order_id VARCHAR(100) UNIQUE NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    side VARCHAR(10) NOT NULL, -- 'buy' or 'sell'
    type VARCHAR(20) NOT NULL, -- 'market', 'limit', 'stop', 'take_profit'
    quantity DECIMAL(20, 8) NOT NULL,
    price DECIMAL(20, 8),
    filled_quantity DECIMAL(20, 8) DEFAULT 0,
    average_price DECIMAL(20, 8),
    status VARCHAR(20) NOT NULL, -- 'pending', 'filled', 'cancelled', 'rejected'
    strategy VARCHAR(50),
    position_id BIGINT REFERENCES positions(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    filled_at TIMESTAMPTZ
);

-- Create signals table for strategy signals
CREATE TABLE IF NOT EXISTS signals (
    id BIGSERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    strategy VARCHAR(50) NOT NULL,
    signal_type VARCHAR(20) NOT NULL, -- 'entry_long', 'entry_short', 'exit'
    timestamp TIMESTAMPTZ NOT NULL,
    price DECIMAL(20, 8) NOT NULL,
    confidence DECIMAL(5, 4), -- 0.0 to 1.0
    stop_loss DECIMAL(20, 8),
    take_profit DECIMAL(20, 8),
    metadata JSONB,
    processed BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create strategy_performance table for tracking strategy metrics
CREATE TABLE IF NOT EXISTS strategy_performance (
    id BIGSERIAL PRIMARY KEY,
    strategy VARCHAR(50) NOT NULL,
    symbol VARCHAR(20) NOT NULL,
    date DATE NOT NULL,
    total_trades INTEGER DEFAULT 0,
    winning_trades INTEGER DEFAULT 0,
    losing_trades INTEGER DEFAULT 0,
    total_pnl DECIMAL(20, 8) DEFAULT 0,
    total_fees DECIMAL(20, 8) DEFAULT 0,
    max_drawdown DECIMAL(10, 4) DEFAULT 0,
    sharpe_ratio DECIMAL(10, 4),
    win_rate DECIMAL(5, 4),
    profit_factor DECIMAL(10, 4),
    avg_win DECIMAL(20, 8),
    avg_loss DECIMAL(20, 8),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(strategy, symbol, date)
);

-- Create risk_events table for tracking risk management events
CREATE TABLE IF NOT EXISTS risk_events (
    id BIGSERIAL PRIMARY KEY,
    event_type VARCHAR(50) NOT NULL, -- 'daily_loss_limit', 'consecutive_losses', 'leverage_breach'
    symbol VARCHAR(20),
    strategy VARCHAR(50),
    timestamp TIMESTAMPTZ NOT NULL,
    description TEXT,
    severity VARCHAR(20) NOT NULL, -- 'info', 'warning', 'critical'
    metadata JSONB,
    resolved BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create system_metrics table for monitoring
CREATE TABLE IF NOT EXISTS system_metrics (
    id BIGSERIAL PRIMARY KEY,
    metric_name VARCHAR(100) NOT NULL,
    metric_value DECIMAL(20, 8) NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    labels JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create hypertable for system_metrics (TimescaleDB)
SELECT create_hypertable('system_metrics', 'timestamp', if_not_exists => TRUE);

-- Create indexes for better query performance
CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol_timeframe_timestamp ON ohlcv(symbol, timeframe, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_trades_symbol_timestamp ON trades(symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_orderbook_symbol_timestamp ON orderbook(symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_positions_symbol_status ON positions(symbol, status);
CREATE INDEX IF NOT EXISTS idx_positions_strategy_opened ON positions(strategy, opened_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_symbol_status ON orders(symbol, status);
CREATE INDEX IF NOT EXISTS idx_orders_order_id ON orders(order_id);
CREATE INDEX IF NOT EXISTS idx_signals_symbol_strategy_timestamp ON signals(symbol, strategy, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_signals_processed ON signals(processed, timestamp);
CREATE INDEX IF NOT EXISTS idx_strategy_performance_strategy_date ON strategy_performance(strategy, date DESC);
CREATE INDEX IF NOT EXISTS idx_risk_events_timestamp ON risk_events(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_risk_events_resolved ON risk_events(resolved, timestamp);
CREATE INDEX IF NOT EXISTS idx_system_metrics_name_timestamp ON system_metrics(metric_name, timestamp DESC);

-- Create functions for automatic timestamp updates
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Create triggers for automatic timestamp updates
CREATE TRIGGER update_positions_updated_at BEFORE UPDATE ON positions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_orders_updated_at BEFORE UPDATE ON orders
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Create retention policies (TimescaleDB)
-- Keep OHLCV data for 90 days
SELECT add_retention_policy('ohlcv', INTERVAL '90 days', if_not_exists => TRUE);

-- Keep trades data for 30 days
SELECT add_retention_policy('trades', INTERVAL '30 days', if_not_exists => TRUE);

-- Keep orderbook data for 7 days
SELECT add_retention_policy('orderbook', INTERVAL '7 days', if_not_exists => TRUE);

-- Keep system metrics for 30 days
SELECT add_retention_policy('system_metrics', INTERVAL '30 days', if_not_exists => TRUE);

-- Create views for common queries
CREATE OR REPLACE VIEW active_positions AS
SELECT 
    p.*,
    (p.size * p.entry_price * p.leverage) as notional_value,
    CASE 
        WHEN p.side = 'long' THEN ((SELECT close FROM ohlcv WHERE symbol = p.symbol ORDER BY timestamp DESC LIMIT 1) - p.entry_price) / p.entry_price * p.leverage
        ELSE (p.entry_price - (SELECT close FROM ohlcv WHERE symbol = p.symbol ORDER BY timestamp DESC LIMIT 1)) / p.entry_price * p.leverage
    END as unrealized_pnl_pct
FROM positions p
WHERE p.status = 'open';

CREATE OR REPLACE VIEW daily_pnl AS
SELECT 
    DATE(closed_at) as date,
    strategy,
    symbol,
    COUNT(*) as trades,
    SUM(pnl) as total_pnl,
    SUM(fees) as total_fees,
    SUM(pnl - fees) as net_pnl,
    AVG(CASE WHEN pnl > 0 THEN pnl END) as avg_win,
    AVG(CASE WHEN pnl < 0 THEN pnl END) as avg_loss,
    COUNT(CASE WHEN pnl > 0 THEN 1 END)::FLOAT / COUNT(*) as win_rate
FROM positions 
WHERE status = 'closed' AND closed_at IS NOT NULL
GROUP BY DATE(closed_at), strategy, symbol
ORDER BY date DESC;

-- Insert initial system configuration
INSERT INTO system_metrics (metric_name, metric_value, timestamp, labels) VALUES
('system_initialized', 1, NOW(), '{"version": "1.0.0"}'),
('database_schema_version', 1, NOW(), '{"component": "database"}')
ON CONFLICT DO NOTHING;

-- Grant permissions
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO trader;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO trader;

-- Success message
DO $$
BEGIN
    RAISE NOTICE 'Crypto AI Trading Platform database initialized successfully!';
    RAISE NOTICE 'TimescaleDB extension: %', CASE WHEN EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN 'ENABLED' ELSE 'NOT AVAILABLE' END;
END $$;
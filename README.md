# Crypto AI Trading Platform

**⚠️ DISCLAIMER: This software is for educational and research purposes only. Not financial advice. Trading cryptocurrencies involves substantial risk of loss. Use at your own risk.**

## Overview

Production-grade, fully-integrated crypto AI trading platform supporting multiple strategies, risk management, and comprehensive monitoring. Designed for safety-first deployment with testnet defaults and hard risk controls.

### Key Features

- **Multi-Strategy AI Trading**: EMA/RSI/MACD, ATR breakout, Bollinger mean-reversion, XGBoost ML, LSTM neural networks
- **Auto Strategy Selection**: Backtests all strategies, picks best meeting thresholds, stays in paper mode if none qualify
- **Hard Risk Management**: R:R=1:2 enforced, 0.5% per-trade risk, 3% daily loss limit, leverage caps
- **Exchange Support**: Binance USD-M Futures (testnet default), extensible to Bybit/OKX
- **Real-time Data**: WebSocket + REST ingestion with TimescaleDB storage
- **Comprehensive Monitoring**: Prometheus + Grafana dashboards, Loki logging, Telegram alerts
- **Paper Trading First**: Safe defaults, extensive backtesting before live deployment

## Architecture

```
crypto-ai-trader/
├── apps/
│   ├── collector/     # Data ingestion (REST + WebSocket)
│   ├── features/      # Feature engineering & indicators
│   ├── strategies/    # 5 trading strategies + auto-selection
│   ├── executor/      # Trade execution with risk management
│   ├── api/          # FastAPI REST endpoints
│   ├── dashboard/    # Streamlit monitoring dashboard
│   └── alerts/       # Telegram notifications
├── infra/            # Prometheus, Grafana, Loki configs
├── configs/          # Trading configuration templates
└── tests/           # Unit tests
```

## Prerequisites

- **Hardware**: Linux server (min 3 vCPU, 8GB RAM) - tested on Contabo VPS
- **Software**: Docker, docker-compose, Python 3.11+
- **Accounts**: Binance account with API keys, Telegram bot (optional)

## Quick Start

### 1. Clone & Setup

```bash
git clone <your-repo-url>
cd crypto-ai-trader
cp .env.example .env
```

### 2. Configure Environment

Edit `.env` with your settings:

```bash
# CRITICAL: Keep these safe defaults initially
MODE=paper
USE_TESTNET=true
EXCHANGE=binanceusdm

# Add your Binance TESTNET API keys
API_KEY=your_testnet_api_key
API_SECRET=your_testnet_secret

# Optional: Telegram alerts
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

### 3. Start Infrastructure

```bash
# Start all services
docker-compose up -d

# Check services are running
docker-compose ps
```

### 4. Initialize Database

```bash
# Initialize TimescaleDB (if available) or PostgreSQL
docker-compose exec postgres psql -U trader -d trader -c "CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;"

# Run database migrations
make init-db
```

### 5. Start Data Collection

```bash
# Start collecting OHLCV data
docker-compose logs -f collector

# Verify data ingestion (wait 2-3 minutes)
docker-compose exec postgres psql -U trader -d trader -c "SELECT COUNT(*) FROM ohlcv;"
```

### 6. Build Features & Backtest

```bash
# Generate technical indicators
make build-features

# Run comprehensive backtests on all strategies
make backtest

# Check results
cat artifacts/selected_strategy.json
```

### 7. Start Paper Trading

```bash
# If strategy selection passed thresholds
make paper

# Monitor via dashboard
open http://localhost:8501

# Check Grafana metrics
open http://localhost:3000  # admin/admin
```

### 8. Go Live (After 2-4 weeks paper success)

**⚠️ ONLY after extensive paper trading validation:**

```bash
# 1. Switch to live mode
sed -i 's/MODE=paper/MODE=live/' .env
sed -i 's/USE_TESTNET=true/USE_TESTNET=false/' .env

# 2. Update to LIVE API keys (trade-only permissions!)
# 3. Set IP whitelist on Binance
# 4. Restart with live mode
make live
```

## Risk Management (HARD ENFORCED)

### Position Sizing
- **Risk per trade**: 0.5% of equity (configurable)
- **Risk:Reward ratio**: 1:2 (hardcoded, cannot be overridden)
- **Stop loss**: ATR-based or percentage-based
- **Take profit**: Always 2x stop distance

### Leverage Control
```python
# Dynamic leverage calculation
stop_distance_pct = abs(entry_price - stop_price) / entry_price
position_size_usd = equity * RISK_PER_TRADE_FRAC / stop_distance_pct
suggested_leverage = min(
    position_size_usd / (equity * 0.1),  # 10% margin usage
    exchange_max_leverage,
    MAX_LEVERAGE_CAP  # Hard cap at 5x default
)
```

### Circuit Breakers
- **Daily loss limit**: 3% of equity → disable new entries
- **Consecutive losses**: 3 losses → 60-120min cooldown
- **Spread filter**: Reject trades if spread > threshold
- **Data freshness**: Reject stale data (>2min old)

## Strategy Details

### S1: EMA Cross + RSI + MACD (Trend Following)
- **Entry Long**: EMA9 > EMA21 AND RSI > 55 AND MACD > Signal
- **Entry Short**: EMA9 < EMA21 AND RSI < 45 AND MACD < Signal
- **Stop Loss**: 1.5x ATR from entry
- **Take Profit**: 3x ATR from entry (maintains 1:2 R:R)

### S2: ATR Breakout + Volatility Filter
- **Entry**: Close > Previous High + ATR_multiplier (configurable)
- **Filter**: Only trade in high volatility regimes
- **Stop Loss**: 1x ATR below entry
- **Take Profit**: 2x ATR above entry

### S3: Bollinger Mean Reversion + RSI Divergence
- **Entry Long**: Price < Lower Band AND RSI < 30
- **Entry Short**: Price > Upper Band AND RSI > 70
- **Stop Loss**: Beyond band + 0.5x ATR
- **Take Profit**: Middle band or 2x risk distance

### S4: XGBoost Classification
- **Features**: 20+ engineered features (momentum, volatility, regime indicators)
- **Model**: Lightweight XGBoost (max_depth=3, n_estimators=100)
- **Entry**: Probability > 0.55 (configurable threshold)
- **Retraining**: Weekly on rolling 3-month window

### S5: LSTM Direction Prediction
- **Architecture**: Single LSTM layer (32 units) + Dense output
- **Input**: 60-bar lookback window of normalized features
- **Training**: Early stopping, dropout regularization
- **CPU Optimized**: Small model for fast inference

## Auto Strategy Selection

The system backtests all strategies and selects the best one meeting these thresholds:

```yaml
selection_criteria:
  min_win_rate: 0.52        # 52%
  min_profit_factor: 1.2    # 1.2x
  max_drawdown: 0.20        # 20%
  min_sharpe: 1.0           # 1.0
  min_trades: 50            # Minimum sample size
```

If no strategy meets ALL criteria → system stays in paper mode and alerts via Telegram.

## Configuration

### Main Config (`configs/config.example.yaml`)

```yaml
trading:
  symbols: ["BTC/USDT", "ETH/USDT"]
  timeframe: "1m"
  risk_per_trade: 0.005     # 0.5%
  daily_max_loss: 0.03      # 3%
  max_leverage_cap: 5
  risk_reward_ratio: 2      # 1:2 (hardcoded)

strategies:
  s1_ema_rsi_macd:
    ema_fast: 9
    ema_slow: 21
    rsi_period: 14
    rsi_entry_long: 55
    rsi_entry_short: 45
    
  s2_atr_breakout:
    atr_period: 14
    breakout_multiplier: 1.5
    volatility_threshold: 0.02
    
  # ... other strategy configs
```

## Monitoring & Alerts

### Grafana Dashboards
- **URL**: http://localhost:3000 (admin/admin)
- **Dashboards**: Trading Overview, Risk Metrics, System Health
- **Key Metrics**: PnL, Drawdown, Win Rate, Sharpe Ratio, Trade Frequency

### Prometheus Metrics
```
trader_pnl_total          # Cumulative P&L
trader_drawdown_current   # Current drawdown %
trader_trades_total       # Total trades counter
trader_win_rate          # Rolling win rate
trader_leverage_current  # Current leverage usage
```

### Telegram Alerts
- Trade entries/exits with R:R details
- Stop loss/take profit hits
- Circuit breaker activations
- System errors and reconnections
- Daily P&L summaries

## API Endpoints

### FastAPI Server (http://localhost:8000)

```bash
GET  /health              # System health check
GET  /positions           # Current open positions
GET  /orders              # Recent orders
GET  /pnl                # P&L summary
GET  /metrics            # Trading metrics
POST /toggle/paper       # Switch paper/live mode
GET  /strategy/selected  # Current active strategy
```

## Makefile Commands

```bash
make bootstrap          # Setup development environment
make init-db           # Initialize database schema
make build-features    # Generate technical indicators
make backtest          # Run strategy backtests
make paper            # Start paper trading
make live             # Start live trading (after validation)
make stop             # Stop all services
make logs SERVICE=collector  # View service logs
make test             # Run unit tests
```

## Deployment with Coolify

### 1. Setup Coolify Server
```bash
# Install Coolify on your VPS
curl -fsSL https://cdn.coollabs.io/coolify/install.sh | bash
```

### 2. Add Database Services
1. **PostgreSQL/TimescaleDB**:
   - Add PostgreSQL service in Coolify
   - Set environment: `POSTGRES_DB=trader`, `POSTGRES_USER=trader`, `POSTGRES_PASSWORD=traderpass`
   - Enable persistent volume: `/var/lib/postgresql/data`

2. **Redis**:
   - Add Redis service
   - Default configuration sufficient

### 3. Deploy Applications
For each app in `apps/`, create a Coolify application:

1. **Collector Service**:
   - Repository: This repo
   - Dockerfile: `apps/collector/Dockerfile`
   - Environment variables from `.env`

2. **Features Service**:
   - Dockerfile: `apps/features/Dockerfile`
   - Run as scheduled job (daily)

3. **Strategies Service**:
   - Dockerfile: `apps/strategies/Dockerfile`
   - Run as scheduled job (daily backtests)

4. **Executor Service**:
   - Dockerfile: `apps/executor/Dockerfile`
   - Always running service

5. **API Service**:
   - Dockerfile: `apps/api/Dockerfile`
   - Expose port 8000
   - Domain: `api.yourtrader.com`

6. **Dashboard Service**:
   - Dockerfile: `apps/dashboard/Dockerfile`
   - Expose port 8501
   - Domain: `dashboard.yourtrader.com`

### 4. Monitoring Stack
1. **Prometheus**: 
   - Custom Docker image with config
   - Persistent volume for data

2. **Grafana**:
   - Official Grafana image
   - Import dashboard from `configs/grafana-dashboards/trading-overview.json`
   - Domain: `grafana.yourtrader.com`

3. **Loki + Promtail**:
   - Log aggregation for all services

## Security Best Practices

### API Key Security
- **Permissions**: Trade-only, NO withdrawals
- **IP Whitelist**: Restrict to your server IP
- **Testnet First**: Always validate on testnet
- **Key Rotation**: Rotate keys monthly

### Server Security
```bash
# Firewall setup
ufw allow 22/tcp      # SSH
ufw allow 80/tcp      # HTTP
ufw allow 443/tcp     # HTTPS
ufw enable

# Fail2ban for SSH protection
apt install fail2ban
```

### Environment Variables
- Never commit real API keys to git
- Use Coolify secrets for production
- Separate testnet/mainnet configurations

## Troubleshooting

### Common Issues

1. **WebSocket Disconnections**:
   ```bash
   # Check collector logs
   docker-compose logs collector
   # Should show reconnection attempts with exponential backoff
   ```

2. **Rate Limiting (429 errors)**:
   ```bash
   # Increase delays in collector/binance_ws.py
   # Check ccxt rate limits in exchange.py
   ```

3. **Clock Synchronization**:
   ```bash
   # Ensure server time is synced
   sudo ntpdate -s time.nist.gov
   ```

4. **Database Connection Issues**:
   ```bash
   # Check PostgreSQL status
   docker-compose exec postgres pg_isready -U trader
   ```

5. **Strategy Selection Fails**:
   ```bash
   # Check backtest results
   cat artifacts/selected_strategy.json
   # All strategies may have failed thresholds (good safety feature!)
   ```

### Performance Tuning

1. **Database Optimization**:
   ```sql
   -- Create indexes for faster queries
   CREATE INDEX idx_ohlcv_symbol_time ON ohlcv(symbol, timestamp);
   CREATE INDEX idx_trades_symbol_time ON trades(symbol, timestamp);
   ```

2. **Memory Usage**:
   ```bash
   # Monitor container memory
   docker stats
   # Adjust feature engineering batch sizes if needed
   ```

## Extending the Platform

### Adding New Strategies

1. Create new strategy file in `apps/strategies/`:
   ```python
   # apps/strategies/s6_your_strategy.py
   from .base import BaseStrategy
   
   class YourStrategy(BaseStrategy):
       def generate_signals(self, df):
           # Your logic here
           return signals
   ```

2. Register in `apps/strategies/runner.py`:
   ```python
   from .s6_your_strategy import YourStrategy
   
   strategies = {
       # ... existing strategies
       's6_your_strategy': YourStrategy()
   }
   ```

### Adding New Exchanges

1. Extend `apps/executor/exchange.py`:
   ```python
   def create_exchange(exchange_name, testnet=True):
       if exchange_name == 'bybit':
           return ccxt.bybit({
               'apiKey': os.getenv('BYBIT_API_KEY'),
               'secret': os.getenv('BYBIT_SECRET'),
               'sandbox': testnet,
           })
   ```

2. Update configuration and environment variables

## Performance Benchmarks

**Expected Performance** (3 vCPU, 8GB RAM):
- Data ingestion: <100ms latency for 1m candles
- Feature engineering: <30s for 1000 bars
- Strategy backtesting: <60s per strategy
- Order execution: <200ms average
- Memory usage: <2GB total across all services

## License

MIT License - See LICENSE file for details.

## Support

For issues and questions:
1. Check troubleshooting section above
2. Review logs: `make logs SERVICE=<service_name>`
3. Verify configuration against examples
4. Test on testnet first, always

---

**Remember: This is experimental software. Start small, test thoroughly, and never risk more than you can afford to lose.**
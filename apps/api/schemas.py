"""
Pydantic schemas for API responses
"""

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    timestamp: datetime
    services: Dict[str, bool]


class PositionResponse(BaseModel):
    id: Optional[int] = None
    symbol: str
    side: str
    size: float
    entry_price: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    leverage: Optional[float] = None
    strategy: Optional[str] = None
    opened_at: datetime
    closed_at: Optional[datetime] = None
    pnl: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    status: str


class OrderResponse(BaseModel):
    id: Optional[int] = None
    order_id: str
    symbol: str
    side: str
    type: str
    quantity: float
    price: Optional[float] = None
    filled_quantity: float
    average_price: Optional[float] = None
    status: str
    strategy: Optional[str] = None
    created_at: datetime
    filled_at: Optional[datetime] = None


class PnLResponse(BaseModel):
    total_pnl: float
    realized_pnl: float
    unrealized_pnl: float
    daily_pnl: float
    total_fees: float
    equity: float
    margin_used: float
    free_margin: float


class TradingMetricsResponse(BaseModel):
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    max_drawdown: float
    sharpe_ratio: float
    avg_win: float
    avg_loss: float
    avg_risk_reward: float
    total_pnl: float


class StrategySelectionResponse(BaseModel):
    selected_strategy: Optional[str]
    paper_only: bool
    timestamp: datetime
    status: str
    selection_criteria: Optional[Dict] = None
    results_summary: Optional[Dict] = None


class SignalResponse(BaseModel):
    id: Optional[int] = None
    symbol: str
    strategy: str
    signal_type: str
    timestamp: datetime
    price: float
    confidence: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    processed: bool
    metadata: Optional[Dict] = None


class RiskStatusResponse(BaseModel):
    daily_pnl: float
    daily_loss_limit: float
    consecutive_losses: int
    max_consecutive_losses: int
    circuit_breaker_active: bool
    circuit_breaker_until: Optional[datetime] = None
    risk_per_trade: float
    max_leverage_cap: float
    account_equity: float